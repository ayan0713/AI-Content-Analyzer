"""FastAPI application factory."""

from collections.abc import Callable

from fastapi import FastAPI, Response, status

from content_analyzer import __version__
from content_analyzer.db import database_is_up, get_engine


def _default_db_check() -> bool:
    return database_is_up(get_engine())


def create_app(db_check: Callable[[], bool] = _default_db_check) -> FastAPI:
    app = FastAPI(title="Content Analyzer", version=__version__)

    @app.get("/healthz", include_in_schema=False)
    def healthz(response: Response) -> dict[str, str]:
        # Public route (ADR-006): reveal only ok/fail, never versions or error details.
        if db_check():
            return {"status": "ok"}
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "fail"}

    return app


app = create_app()
