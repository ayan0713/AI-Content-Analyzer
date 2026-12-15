# Context pack: personal content intelligence app

Paste this at the start of any review conversation (ChatGPT, Gemini, Grok). Answer within these constraints.

## Product
A personal app for one user (the owner; ranking goal: landing a 2027 forward-deployed engineer (FDE) or AI engineer internship) that collects
saved content from **Instagram and X**, imports history, captures new saves, analyses them with AI, ranks what is
worth attention, groups duplicates, and turns a few items into actions. Daily use for years.

## Hard constraints
- Budget: as cheap as possible; target ~$8-11/month total.
- Python backend; one cheap VPS; iPhone + Chrome.
- No scraping, no automation of logged-in Instagram or X sessions, no downloading platform videos.
- Instagram has no API for saved posts: history = account export; new saves = iOS Shortcut share or Chrome extension
  (user-triggered), plus monthly re-export for reconciliation.
- X: official API v2 bookmarks endpoints, pay-per-use (~$0.001 per bookmark read, same post billed once per day).

## Stack (ADR-001..003)
FastAPI + Pydantic + SQLAlchemy/Alembic; Postgres 16 + pgvector (self-hosted, exact search, no ANN index yet); Procrastinate queue + 5-min outbox sweeper; React/Vite static
frontend; Docker Compose on the owner's laptop for now (ADR-007; Hetzner/Google Cloud later, with Caddy); local embeddings (bge-small, 384d); Claude Haiku 5.5 (`claude-haiku-5-5`) for per-item
analysis, Sonnet 5.5 (`claude-sonnet-5-5`) only on demand, model IDs set by env vars, $0.50/day LLM budget guard; nightly encrypted backups to Cloudflare R2.

## Core contract (ADR-004)
Every capture path -> `POST /api/captures` with a CaptureEnvelope -> raw payload persisted + item upserted + job
enqueued -> worker stages: fetch (outbound links only, never instagram.com/x.com), extract, analyse, embed, score.
Idempotent by canonical key; monotonic merge (never loses or clobbers data). Two statuses: processing_status
(machine: discovered, queued, processing, processed, needs_review, failed, source_unavailable) and triage_status
(user: inbox, kept, acted_on, snoozed, archived, dismissed). Lure items get an "attach DM link" flow.

## What real data showed (259 Instagram saves, 2026)
250 Reels / 9 posts; 60% are "comment X and I'll DM you" lures; 11% have rich captions; one creator = 22 saves;
the highest-value items are time-bound (internships, fellowships). So: triage, de-dup and expiry matter more than summaries.

## ADRs (status)
- 001 Python/FastAPI on one VPS; app = API + worker in one process - proposed
- 002 Self-hosted Postgres + pgvector - proposed
- 003 Procrastinate queue - proposed
- 004 CaptureEnvelope + single ingestion API - proposed
- 005 Muse is optional, never a dependency - proposed
- 006 Auth: UI private over Tailscale; only POST /api/captures (bearer token) and /healthz public - proposed
- 007 Laptop first ($0): phone saves via an iCloud Drive file imported every 5 min; no public surface - proposed

## Rules for reviewers
Do not propose a different overall stack unless a constraint makes this one impossible. Mark uncertain facts UNVERIFIED.
Prefer concrete failure modes and alternatives over general advice.
