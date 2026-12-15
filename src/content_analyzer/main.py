"""FastAPI application factory."""

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Response, status
from sqlalchemy.orm import Session

from content_analyzer import __version__
from content_analyzer.auth import require_capture_token
from content_analyzer.captures import ingest
from content_analyzer.contracts import CaptureEnvelope, CaptureResult
from content_analyzer.db import database_is_up, get_engine, get_session
from content_analyzer.limits import BodySizeLimitMiddleware
from content_analyzer.urls import InvalidUrlError


def _default_db_check() -> bool:
    return database_is_up(get_engine())


def create_app(db_check: Callable[[], bool] = _default_db_check) -> FastAPI:
    app = FastAPI(title="Content Analyzer", version=__version__)
    app.add_middleware(BodySizeLimitMiddleware)

    @app.get("/healthz", include_in_schema=False)
    def healthz(response: Response) -> dict[str, str]:
        # Public route (ADR-006): reveal only ok/fail, never versions or error details.
        if db_check():
            return {"status": "ok"}
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "fail"}

    @app.post("/api/captures", status_code=status.HTTP_202_ACCEPTED)
    def post_capture(
        envelope: CaptureEnvelope,
        token_id: Annotated[int, Depends(require_capture_token)],
        session: Annotated[Session, Depends(get_session)],
    ) -> CaptureResult:
        """Public capture endpoint (ADR-004, ADR-006). Persists, merges and returns 202."""
        try:
            result = ingest(session, envelope, capture_token_id=token_id)
        except InvalidUrlError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
        session.commit()
        return result

    return app


app = create_app()
