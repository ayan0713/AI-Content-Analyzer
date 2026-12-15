# Working in this repo (for people and AI tools: Claude, Cursor, others)

Read `docs/context-pack.md` first, then the ADR for the area you touch (`docs/adr/`).

## Rules
- The repo is **public**. Never commit personal exports, CSVs, tokens or `.env`. Fixtures use invented data.
- No scraping, no automation of logged-in Instagram/X sessions, no downloading platform media.
  The worker never fetches instagram.com or x.com (ADR-004).
- An ADR change needs the owner's approval. Code that contradicts an accepted ADR needs a new ADR first.
- Small PRs: one concern each, with tests. CI must be green before merge.
- Procrastinate is pinned (`~=3.12.0`); upgrading it needs an Alembic migration with its SQL migrations.
- Background work: add a stage to `processing.STAGES`; stages must be safe to re-run.
- Model IDs come from env vars (`LLM_MODEL_*`), never hard-coded in logic.

## Layout
- `src/content_analyzer/` application package (FastAPI app, config, db, `models.py` tables)
- `src/content_analyzer/migrations/` Alembic migrations; change `models.py`, then
  `uv run alembic revision --autogenerate -m "..."` and review the file by hand
- `tests/` pytest; tests marked `db` need `DATABASE_URL`
- `web/` React + Vite inbox page (TypeScript); `src/types.ts` mirrors `api_items.py`, keep them in step
- `docs/adr/` decision records; `docs/reviews/` external review dispositions

## Commands
- `uv sync` install; `uv run pytest` test; `uv run ruff check . && uv run ruff format .` lint/format;
  `uv run mypy src` types; `uv run alembic upgrade head` migrate; `docker compose up --build` full local stack.
- Web: `cd web && npm ci`, then `npm run dev` (proxies /api to :8000), `npm run typecheck`, `npm test`, `npm run build`.
