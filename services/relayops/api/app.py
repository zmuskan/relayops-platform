"""FastAPI app factory. Dependencies come in as arguments so tests can pass fakes."""

from collections.abc import Callable

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from relayops.db.engine import DatabaseUnavailable


def create_app(db_ping: Callable[[], None]) -> FastAPI:
    app = FastAPI(title="RelayOps")

    @app.get("/health")
    def health() -> JSONResponse:
        # Plain def: FastAPI runs it in a threadpool, so the blocking ping cannot stall the loop.
        try:
            db_ping()
        except DatabaseUnavailable:
            # No exception text in the body: it may leak host or credential details.
            return JSONResponse(
                status_code=503, content={"status": "degraded", "db": "unavailable"}
            )
        return JSONResponse(content={"status": "ok", "db": "ok"})

    return app
