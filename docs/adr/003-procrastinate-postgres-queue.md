# ADR-003: Procrastinate (Postgres-backed) for jobs, plus an outbox sweeper

- Status: proposed (revised 2026-12-15 after Gemini review)
- Date: 2026-12-15
- Reviewed by: Gemini (2026-12-15); ChatGPT (pending)

## Context
Need background processing, periodic jobs, retries, and no lost work if the process crashes.
Review finding: same-transaction enqueue only works if SQLAlchemy and Procrastinate share a psycopg v3 connection.

## Decision
- Procrastinate on the same Postgres, psycopg v3 everywhere (`postgresql+psycopg://`). No asyncpg.
- **Durability does not depend on atomic enqueue.** The item row's `processing_status` is the source of truth
  (outbox pattern). We still try to enqueue in the same transaction (Day-1 spike), and a **sweeper** job every
  5 minutes enqueues any item in `discovered`/`queued` with no live job, and resets items stuck in `processing`
  for > 30 min. A lost enqueue therefore delays work by at most 5 minutes; it never loses it.
- Queues: `capture` (high), `process` (normal), `backfill` (low), `maintenance` (low).
- Retries: 5 attempts, exponential backoff 30 s -> 2 h with jitter; honour `retry-after`. Final failure ->
  `processing_status = failed`, visible on dashboard, never deleted.
- Periodic tasks (Procrastinate): X sync every 3 h; X reconcile weekly; sweeper every 5 min; nightly re-score;
  weekly prune of succeeded jobs older than 14 days.
- **Heartbeat is not a queue job.** A host systemd timer curls `http://localhost/healthz` every 5 min and pings
  Healthchecks.io only if `/healthz` reports DB ok and a worker heartbeat (a single upserted row) newer than 10 min.
- **Nightly re-scoring is deterministic** SQL/Python (goal similarity, expiry decay, feedback). It never calls an LLM.
- **LLM spend guard:** a daily budget (default $0.50) checked before every LLM call; over budget -> jobs wait until
  the next day and an alert is sent.

### X OAuth token handling (from review)
- Scopes: `bookmark.read tweet.read users.read offline.access`. Access tokens last 2 h
  ([X docs](https://docs.x.com/fundamentals/authentication/oauth-2-0/authorization-code.md)).
- Treat refresh tokens as single-use and rotating (widely reported, not stated in the docs): refresh under
  `pg_advisory_xact_lock(<x_account_lock>)`, store the new access + refresh token and **commit before** any API call.
- Only one X job runs at a time (Procrastinate `lock="x-sync"`), so sync and reconcile cannot race.
- On 401 / `invalid_grant`: set source status `reauth_required`, stop X jobs, alert.
- Incremental sync stops paginating at the first known tweet id.

## Implementation notes (worker PR, 2026-12-15)
- **Day-1 spike resolved by design:** captures do not enqueue at all. They leave the item `discovered`; the sweeper
  (every 5 min) defers one `process_item` job per waiting item with `queueing_lock="item:<id>"`, so re-sweeping never
  duplicates a job. No shared SQLAlchemy/Procrastinate connection is needed. Worst-case pickup delay: 5 minutes.
- `claim` moves `discovered|queued -> processing` atomically; `finish` only leaves `processing`, so a reset or a
  re-capture during processing is never overwritten. Failure -> `queued` (retry) or `failed` on the last of 5 attempts.
- Worker heartbeat uses Procrastinate's own `procrastinate_workers.last_heartbeat`; `/healthz` requires it to be
  < 10 min old when `RUN_WORKER=true`. No extra heartbeat table.
- Procrastinate is pinned `~=3.12.0`; its schema is applied by an Alembic migration. Upgrades need a new migration
  that runs Procrastinate's own SQL migration files.

## Consequences
- + No new infrastructure; crash-safe even if atomic enqueue fails; no job-table bloat.
