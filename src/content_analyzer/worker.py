"""Procrastinate app, tasks and periodic jobs (ADR-003).

Queues: `process` (items), `maintenance` (sweeper, pruning). Jobs carry only an item id; the item
row is the source of truth, so a lost or duplicated job can never lose or double-process work.
"""

import asyncio
import contextlib
import logging
from pathlib import Path

import procrastinate
from procrastinate import JobContext, RetryStrategy, builtin_tasks
from procrastinate.exceptions import AlreadyEnqueued

from content_analyzer import processing
from content_analyzer.analysis import AnalysisRefusedError, BudgetExceededError
from content_analyzer.config import get_settings
from content_analyzer.db import get_sessionmaker
from content_analyzer.importers.inbox_file import import_file

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 5
# Waits of roughly 36 s, 66 s, 4 min, 22 min, 2.2 h between attempts.
RETRY = RetryStrategy(max_attempts=MAX_ATTEMPTS, wait=30, exponential_wait=6)

proc_app = procrastinate.App(
    connector=procrastinate.PsycopgConnector(conninfo=get_settings().libpq_url),
)


@proc_app.task(name="process_item", queue="process", retry=RETRY, pass_context=True)
def process_item(context: JobContext, *, item_id: int) -> str:
    attempts = context.job.attempts if context.job else 0
    with get_sessionmaker()() as session:
        item = processing.claim(session, item_id)
        session.commit()
        if item is None:
            return "skipped"  # already processed, or another job has it
        try:
            processing.run_stages(session, item)
        except BudgetExceededError:
            session.rollback()
            processing.finish(session, item_id, "queued")  # the sweeper retries after midnight UTC
            session.commit()
            return "budget"
        except AnalysisRefusedError:
            session.rollback()
            processing.finish(session, item_id, "needs_review")
            session.commit()
            return "refused"
        except Exception:
            session.rollback()
            last = attempts + 1 >= MAX_ATTEMPTS
            processing.finish(session, item_id, "failed" if last else "queued")
            session.commit()
            raise
        processing.finish(session, item_id, "processed")
        session.commit()
    return "processed"


def _sweep_once() -> list[int]:
    with get_sessionmaker()() as session:
        reset = processing.reset_stuck(session)
        ids = processing.waiting_items(session)
        session.commit()
    if reset:
        log.warning("sweeper reset %d stuck items", reset)
    return ids


@proc_app.periodic(cron="*/5 * * * *", periodic_id="sweep")
@proc_app.task(name="sweep", queue="maintenance", queueing_lock="sweep")
async def sweep(timestamp: int) -> int:
    """Enqueue every waiting item that has no pending job. Safe to run any number of times."""
    ids = await asyncio.to_thread(_sweep_once)
    queued: list[int] = []
    for item_id in ids:
        # One pending job per item: the queueing lock makes re-sweeping harmless.
        with contextlib.suppress(AlreadyEnqueued):
            await process_item.configure(queueing_lock=f"item:{item_id}").defer_async(
                item_id=item_id
            )
        queued.append(item_id)
    await asyncio.to_thread(_mark_queued, queued)
    return len(queued)


def _mark_queued(ids: list[int]) -> None:
    with get_sessionmaker()() as session:
        processing.mark_queued(session, ids)
        session.commit()


def _import_inbox_file(path: Path) -> str:
    with get_sessionmaker()() as session:
        report = import_file(session, path)
        session.commit()
    if report.created or report.merged or report.failed:
        log.info("inbox file: %s", report.summary())
    return report.summary()


@proc_app.periodic(cron="*/5 * * * *", periodic_id="import-inbox-file")
@proc_app.task(name="import_inbox_file", queue="maintenance", queueing_lock="import-inbox-file")
async def import_inbox_file(timestamp: int) -> str:
    """Import phone saves from the iCloud Drive file (ADR-007). New items wait for the sweeper."""
    path = get_settings().inbox_file
    if path is None:
        return "disabled"
    return await asyncio.to_thread(_import_inbox_file, path)


@proc_app.periodic(cron="0 4 * * 0", periodic_id="prune-jobs")
@proc_app.task(name="prune_jobs", queue="maintenance", pass_context=True)
async def prune_jobs(context: JobContext, timestamp: int) -> None:
    """Weekly: delete succeeded jobs older than 14 days (failed ones are kept)."""
    await builtin_tasks.remove_old_jobs(context, max_hours=14 * 24)


async def run_worker() -> None:
    settings = get_settings()
    await proc_app.run_worker_async(
        queues=["process", "maintenance"],
        concurrency=settings.worker_concurrency,
        install_signal_handlers=False,
    )
