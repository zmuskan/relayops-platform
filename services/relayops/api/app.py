"""FastAPI app factory. Dependencies come in as arguments so tests can pass fakes."""

from collections.abc import Callable

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictStr

from relayops.api.cases import DecisionRefused
from relayops.db.engine import DatabaseUnavailable
from relayops.ml.inference import IntentClassifier

MAX_TEXT_CHARS = 2000


class ClassifyRequest(BaseModel):
    text: StrictStr


def _decision_refused(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, DecisionRefused)
    return JSONResponse(
        status_code=exc.status_code, content={"detail": exc.reason}, background=exc.background
    )


def _invalid_request(_: Request, exc: Exception) -> JSONResponse:
    """FastAPI's answer without the input, which may be impossible to send back as JSON."""
    assert isinstance(exc, RequestValidationError)
    errors = [{k: e[k] for k in ("type", "loc", "msg")} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})


def create_app(
    db_ping: Callable[[], None],
    classifier: IntentClassifier | None = None,
    cases: APIRouter | None = None,
) -> FastAPI:
    app = FastAPI(title="RelayOps")
    app.add_exception_handler(RequestValidationError, _invalid_request)
    if cases is not None:
        app.include_router(cases)
        app.add_exception_handler(DecisionRefused, _decision_refused)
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
