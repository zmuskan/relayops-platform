"""FastAPI app factory. Dependencies come in as arguments so tests can pass fakes."""

from collections.abc import Callable
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictStr
from starlette.middleware.trustedhost import TrustedHostMiddleware

from relayops.api.cases import DecisionRefused
from relayops.db.console import UnknownRecord
from relayops.db.engine import DatabaseUnavailable
from relayops.ml.inference import IntentClassifier

MAX_TEXT_CHARS = 2000
# There is no login, so the API answers only to this machine's own names. Otherwise a web page
# could re-point its name here (DNS rebinding) and pass the check of Origin against Host.
LOCAL_HOSTS = ("localhost", "127.0.0.1")

READ_ONLY_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def refuse_other_sites(request: Request) -> None:
    """Only our own pages may change anything.

    A browser sends a POST without a body to any site unasked, so without this check every
    web page could start a run here. Programs send no Origin and are not affected.
    """
    origin = request.headers.get("origin")
    if request.method in READ_ONLY_METHODS or origin is None:
        return
    if urlsplit(origin).netloc != request.headers.get("host"):
        raise HTTPException(403, "cross_site_request")


class ClassifyRequest(BaseModel):
    text: StrictStr


def _decision_refused(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, DecisionRefused)
    return JSONResponse(
        status_code=exc.status_code, content={"detail": exc.reason}, background=exc.background
    )


def _unknown_record(_: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(exc)})


def _invalid_request(_: Request, exc: Exception) -> JSONResponse:
    """FastAPI's answer without the input, which may be impossible to send back as JSON."""
    assert isinstance(exc, RequestValidationError)
    errors = [{k: e[k] for k in ("type", "loc", "msg")} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})


def create_app(
    db_ping: Callable[[], None],
    classifier: IntentClassifier | None = None,
    *routers: APIRouter,
) -> FastAPI:
    app = FastAPI(title="RelayOps", dependencies=[Depends(refuse_other_sites)])
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=LOCAL_HOSTS)
    app.add_exception_handler(RequestValidationError, _invalid_request)
    app.add_exception_handler(DecisionRefused, _decision_refused)
    app.add_exception_handler(UnknownRecord, _unknown_record)
    for router in routers:
        app.include_router(router)
    model_status = "ok" if classifier is not None else "not_loaded"

    @app.get("/health")
    def health() -> JSONResponse:
        # Plain def: FastAPI runs it in a threadpool, so the blocking ping cannot stall the loop.
        try:
            db_ping()
        except DatabaseUnavailable:
            # No exception text in the body: it may leak host or credential details.
            return JSONResponse(
                status_code=503,
                content={"status": "degraded", "db": "unavailable", "model": model_status},
            )
        return JSONResponse(content={"status": "ok", "db": "ok", "model": model_status})

    @app.post("/classify")
    def classify(request: ClassifyRequest) -> JSONResponse:
        # Plain def: inference is CPU-bound, so it runs in the threadpool, not the event loop.
        text = request.text.strip()
        if not text or len(text) > MAX_TEXT_CHARS:
            raise HTTPException(
                status_code=422, detail=f"text must be 1-{MAX_TEXT_CHARS} characters after trim"
            )
        if classifier is None:
            raise HTTPException(status_code=503, detail="intent model not loaded")
        prediction = classifier.predict(text)
        return JSONResponse(
            content={
                "intent": prediction.intent,
                "workflow": prediction.workflow,
                "confidence": prediction.confidence,
                "top3": [{"intent": i, "confidence": c} for i, c in prediction.top3],
                "uncertain": prediction.uncertain,
            }
        )

    return app
