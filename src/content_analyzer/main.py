"""FastAPI application factory."""

import asyncio
import contextlib
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Response, status
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from content_analyzer import __version__
from content_analyzer.api_items import router as items_router
from content_analyzer.auth import require_capture_token
from content_analyzer.captures import ingest
from content_analyzer.config import get_settings
from content_analyzer.contracts import CaptureEnvelope, CaptureResult
from content_analyzer.db import database_is_up, get_engine, get_session, worker_is_alive
from content_analyzer.limits import BodySizeLimitMiddleware
from content_analyzer.urls import InvalidUrlError


def _default_health_check() -> bool:
    engine = get_engine()
    if not database_is_up(engine):
        return False
    return worker_is_alive(engine) if get_settings().run_worker else True


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Start the Procrastinate worker in this process when RUN_WORKER=true (ADR-001)."""
    if not get_settings().run_worker:
        yield
        return
    from content_analyzer.worker import proc_app, run_worker

    async with proc_app.open_async():
        task = asyncio.create_task(run_worker(), name="procrastinate-worker")
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task


def create_app(
    db_check: Callable[[], bool] = _default_health_check, web_dir: Path | None = None
) -> FastAPI:
    app = FastAPI(title="Content Analyzer", version=__version__, lifespan=lifespan)
    app.add_middleware(BodySizeLimitMiddleware)
    app.include_router(items_router)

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

    # Last, so API routes always win. Private like /api/items: Caddy must not expose it (ADR-006).
    web_dir = web_dir if web_dir is not None else get_settings().web_dist_dir
    if (web_dir / "index.html").is_file():
        app.mount("/", StaticFiles(directory=web_dir, html=True), name="web")

    return app


app = create_app()
