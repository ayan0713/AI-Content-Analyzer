# AI-Content-Analyzer

Analyzing, documenting, and reporting saved social media posts.

A personal app that collects the posts I save on **Instagram** and **X**, analyses them with AI,
ranks what is worth my attention, groups duplicates, and turns the best ones into actions.
Built to run for one person on a ~$6/month VPS.

> Status: Phase 1 in progress (database schema). Design decisions live in [`docs/adr/`](docs/adr/).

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

Development without Docker for the app:

```bash
uv sync
docker compose up -d postgres
uv run alembic upgrade head   # create or update tables
uv run uvicorn content_analyzer.main:app --reload
```

## Checks

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy src
uv run pytest
```

## Privacy

This repository is public. Personal exports, CSVs and `.env` files are git-ignored and must never be
committed. Test fixtures use made-up data only.
