"""Item processing state machine and the outbox sweeper (ADR-003).

`items.processing_status` is the source of truth, not the job queue:

    discovered/queued --claim--> processing --stages ok--> processed
                                            --error, retries left--> queued
                                            --error, last attempt--> failed

The sweeper re-queues anything a lost job left behind, so no item can be forgotten. Stages that
are listed in STAGES; this module owns the transitions. A stage may raise
BudgetExceededError (item waits, no retry consumed) or AnalysisRefusedError (needs_review).
"""

from collections.abc import Callable
from datetime import timedelta

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from content_analyzer.models import Item

STUCK_AFTER = timedelta(minutes=30)
SWEEP_BATCH = 500

Stage = Callable[[Session, Item], None]


def analysis_stage(session: Session, item: Item) -> None:
    from content_analyzer.analysis import analyze_item

    analyze_item(session, item)


# Ordered processing stages. Each one must be safe to re-run (jobs can retry).
STAGES: list[Stage] = [analysis_stage]


def claim(session: Session, item_id: int) -> Item | None:
    """Move an item to `processing` if it is waiting. Returns None if someone else has it."""
    claimed = session.execute(
        update(Item)
        .where(Item.id == item_id, Item.processing_status.in_(("discovered", "queued")))
        .values(processing_status="processing", processing_updated_at=text("now()"))
        .returning(Item.id)
    ).scalar_one_or_none()
    if claimed is None:
        return None
    return session.get(Item, item_id, populate_existing=True)


def finish(session: Session, item_id: int, status: str) -> None:
    """Leave `processing` for `status`. A no-op if the item was reset or re-captured meanwhile."""
    session.execute(
        update(Item)
        .where(Item.id == item_id, Item.processing_status == "processing")
        .values(processing_status=status, processing_updated_at=text("now()"))
    )


def run_stages(session: Session, item: Item, stages: list[Stage] | None = None) -> None:
    for stage in STAGES if stages is None else stages:
        stage(session, item)


def reset_stuck(session: Session) -> int:
    """Items left in `processing` by a crashed worker go back to `queued`."""
    result = session.execute(
        text(
            "UPDATE items SET processing_status = 'queued', processing_updated_at = now()"
            " WHERE processing_status = 'processing'"
            " AND processing_updated_at < now() - make_interval(secs => :secs)"
        ),
        {"secs": STUCK_AFTER.total_seconds()},
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


def waiting_items(session: Session, limit: int = SWEEP_BATCH) -> list[int]:
    return list(
        session.scalars(
            select(Item.id)
            .where(Item.processing_status.in_(("discovered", "queued")))
            .order_by(Item.id)
            .limit(limit)
        )
    )


def mark_queued(session: Session, item_ids: list[int]) -> None:
    if item_ids:
        session.execute(
            update(Item)
            .where(Item.id.in_(item_ids), Item.processing_status == "discovered")
            .values(processing_status="queued", processing_updated_at=text("now()"))
        )
