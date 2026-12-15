"""Processing state machine, sweeper and worker against a real Postgres (ADR-003)."""

import asyncio
from collections.abc import Iterator

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from content_analyzer import processing
from content_analyzer.captures import ingest
from content_analyzer.contracts import CaptureEnvelope
from content_analyzer.models import Item
from tests.conftest import needs_db
from tests.test_urls import fake_shortcode

pytestmark = [pytest.mark.db, needs_db]


def new_item(session: Session, n: int = 0) -> int:
    from datetime import UTC, datetime

    code = fake_shortcode(datetime(2026, 1, 1 + n, tzinfo=UTC))
    result = ingest(
        session,
        CaptureEnvelope(
            capture_method="share", original_url=f"https://www.instagram.com/reel/{code}/"
        ),
    )
    session.commit()
    return result.item_id


def status(session: Session, item_id: int) -> str:
    session.expire_all()
    return session.get_one(Item, item_id).processing_status


def test_claim_is_exclusive(session: Session) -> None:
    item_id = new_item(session)
    assert processing.claim(session, item_id) is not None
    session.commit()
    assert processing.claim(session, item_id) is None
    processing.finish(session, item_id, "processed")
    session.commit()
    assert status(session, item_id) == "processed"


def test_finish_ignores_items_no_longer_processing(session: Session) -> None:
    item_id = new_item(session)
    processing.finish(session, item_id, "processed")  # never claimed
    session.commit()
    assert status(session, item_id) == "discovered"


def test_stuck_items_are_reset(session: Session) -> None:
    item_id = new_item(session)
    processing.claim(session, item_id)
    session.execute(text("UPDATE items SET processing_updated_at = now() - interval '31 minutes'"))
    assert processing.reset_stuck(session) == 1
    session.commit()
    assert status(session, item_id) == "queued"


# ---------- full loop through Procrastinate ----------


@pytest.fixture
def no_stages() -> Iterator[None]:
    saved = list(processing.STAGES)
    processing.STAGES.clear()
    yield
    processing.STAGES[:] = saved


def run(coro_factory):  # type: ignore[no-untyped-def]
    from content_analyzer.worker import proc_app

    async def go():  # type: ignore[no-untyped-def]
        async with proc_app.open_async():
            return await coro_factory()

    return asyncio.run(go())


def drain() -> None:
    """Run the worker until no job is ready, then stop."""
    from content_analyzer.worker import proc_app

    run(
        lambda: proc_app.run_worker_async(
            queues=["process"], wait=False, install_signal_handlers=False
        )
    )


def jobs(session: Session) -> list[tuple[str, str, int]]:
    rows = session.execute(
        text("SELECT task_name, status::text, attempts FROM procrastinate_jobs ORDER BY id")
    ).all()
    return [tuple(r) for r in rows]  # type: ignore[misc]


def test_sweep_then_worker_processes_items(session: Session, no_stages: None) -> None:
    from content_analyzer.worker import sweep

    a, b = new_item(session, 0), new_item(session, 1)
    assert run(lambda: sweep(timestamp=0)) == 2
    assert {status(session, a), status(session, b)} == {"queued"}
    assert run(lambda: sweep(timestamp=0)) == 2  # second sweep: no duplicate jobs
    assert len(jobs(session)) == 2

    drain()
    assert {status(session, a), status(session, b)} == {"processed"}
    assert run(lambda: sweep(timestamp=0)) == 0


def test_failing_stage_requeues_then_fails_on_last_attempt(session: Session) -> None:
    from content_analyzer import worker

    def boom(_s: Session, _i: Item) -> None:
        raise RuntimeError("stage failed")

    item_id = new_item(session)
    saved = list(processing.STAGES)
    processing.STAGES[:] = [boom]
    try:
        run(lambda: worker.sweep(timestamp=0))
        drain()
        assert status(session, item_id) == "queued"  # will retry
        assert jobs(session)[0][1:] == ("todo", 1)

        # Simulate the final attempt.
        session.execute(
            text("UPDATE procrastinate_jobs SET attempts = :n, scheduled_at = now()"),
            {"n": worker.MAX_ATTEMPTS - 1},
        )
        session.commit()
        drain()
        assert status(session, item_id) == "failed"
    finally:
        processing.STAGES[:] = saved


def test_budget_and_refusal_do_not_consume_retries(session: Session) -> None:
    from content_analyzer import worker
    from content_analyzer.analysis import AnalysisRefusedError, BudgetExceededError

    def over_budget(_s: Session, _i: Item) -> None:
        raise BudgetExceededError

    def refused(_s: Session, _i: Item) -> None:
        raise AnalysisRefusedError("declined")

    saved = list(processing.STAGES)
    try:
        a = new_item(session, 0)
        processing.STAGES[:] = [over_budget]
        run(lambda: worker.sweep(timestamp=0))
        drain()
        assert status(session, a) == "queued"
        assert jobs(session)[0][1] == "succeeded"  # no retry scheduled; the sweeper re-queues

        b = new_item(session, 1)
        processing.STAGES[:] = [refused]
        run(lambda: worker.sweep(timestamp=0))
        drain()
        assert status(session, b) == "needs_review"
    finally:
        processing.STAGES[:] = saved
