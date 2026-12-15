# AI-Content-Analyzer

Analyzing, documenting, and reporting saved social media posts.

A personal app that collects the posts I save on **Instagram** and **X**, analyses them with AI,
ranks what is worth my attention, groups duplicates, and turns the best ones into actions.
Built to run for one person on a ~$6/month VPS.

> Status: Phase 1 in progress: capture, import, worker and AI analysis. Design decisions live in [`docs/adr/`](docs/adr/).

## How it works (planned)

```
Instagram export ─┐
iOS Shortcut ─────┤
Chrome extension ─┼─► POST /api/captures ─► Postgres (items + raw payloads) ─► worker
X bookmarks API ──┘                                                            │
                                     extract ─► analyse (Claude) ─► embed ─► score
```

- No scraping and no automation of logged-in sessions. Instagram history comes from the official
  account export; new saves come from user-triggered sharing.
- Stack: Python 3.12, FastAPI, SQLAlchemy, Postgres 16 + pgvector, Procrastinate, React + Vite.
  See [ADR-001](docs/adr/001-python-fastapi-single-vps.md).

## Run it locally

Requirements: [Docker Desktop](https://www.docker.com/products/docker-desktop/) and
[uv](https://docs.astral.sh/uv/).

```bash
cp .env.example .env          # then edit the password
docker compose up --build     # Postgres + app on http://127.0.0.1:8000
curl http://127.0.0.1:8000/healthz
```

Then open http://127.0.0.1:8000 for the inbox.

Development without Docker for the app:

```bash
uv sync
docker compose up -d postgres
uv run alembic upgrade head   # create or update tables
uv run uvicorn content_analyzer.main:app --reload
```

## Send a capture

```bash
uv run python -m content_analyzer.tokens create shortcut     # prints a token once
curl -X POST http://127.0.0.1:8000/api/captures \
  -H "Authorization: Bearer <token>" -H "Content-Type: application/json" \
  -d '{"capture_method": "share", "original_url": "https://www.instagram.com/reel/<code>/"}'
# -> 202 {"item_id": 1, "capture_id": 1, "outcome": "created"}
```

## Save from your iPhone

Free, with no server: an iOS Shortcut appends each shared link to a file in iCloud Drive, and the app imports
that file every 5 minutes while it runs (ADR-007). Setup: [docs/iphone-shortcut.md](docs/iphone-shortcut.md).

## Import your Instagram history

Request your data from Instagram (Accounts Center, Your information and permissions, Export your
information, choose **Saved**, format **JSON**). Then:

```bash
uv run python -m content_analyzer.importers.instagram ~/Downloads/instagram-export.zip --dry-run
uv run python -m content_analyzer.importers.instagram ~/Downloads/instagram-export.zip
# -> 259 saves: 259 new, 0 merged, 0 already imported, 0 failed
```

Re-running the same export is safe: saves already imported are skipped.

## AI analysis

Each item gets one Claude Haiku call: a short summary, topics, relevance to your goals (0-3), a
suggested action (apply, build, learn, read, get_link) and any deadline. Spend is capped by
`LLM_DAILY_BUDGET_USD` (default $0.50/day) and logged in `llm_usage`.

```bash
# after setting ANTHROPIC_API_KEY in .env, analyse everything processed without a key:
uv run python -m content_analyzer.analysis backfill
```

## Web inbox

A single page that lists your saves ranked by relevance and deadline, with Keep, Done, Dismiss,
Snooze, notes and your own deadlines. The Docker image builds it and the app serves it at `/`.
It is private: like `/api/items`, it must only be reachable on localhost or over Tailscale (ADR-006).

To work on the page with live reload (needs Node 22), run the app as above, then:

```bash
cd web
npm install
npm run dev                   # http://localhost:5173, /api is proxied to the app on :8000
```

## Checks

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy src
uv run pytest
cd web && npm run typecheck && npm test
```

## Privacy

This repository is public. Personal exports, CSVs and `.env` files are git-ignored and must never be
committed. Test fixtures use made-up data only.
