# ADR-001: Python (FastAPI) on a single cheap VPS

- Status: proposed (revised 2026-12-15 after Gemini review)
- Date: 2026-12-15
- Amended by: ADR-007 (laptop first, no public surface for now)
- Deciders: Owner (accepts), Claude (proposes)
- Reviewed by: Gemini (2026-12-15); ChatGPT (pending)

## Context
Personal app, one user, budget "as cheap as possible", Python preferred, cheap VPS preferred.
Scope: Instagram + X only. Volume: ~260 Instagram saves in 2026, X just started.

## Decision
- Backend, API and worker in Python 3.12: FastAPI, Pydantic v2, SQLAlchemy 2 (psycopg v3 driver), Alembic.
- Frontend: React + Vite + TypeScript + Tailwind + shadcn/ui, built to static files (no Node server in production).
- Docker Compose on one VPS with **three** containers: `caddy`, `app`, `postgres`.
  `app` runs FastAPI **and** the Procrastinate worker in one process (worker started in the FastAPI lifespan),
  so the embedding model is loaded exactly once. Split into two containers only if CPU contention is measured.
- Default host: Hetzner CX23 (2 vCPU, 4 GB RAM, 40 GB), Germany, ~EUR 6/month.

## Operational guardrails (from review)
- 2 GB swap file on the host; `vm.swappiness=10`.
- Images are built in GitHub Actions and pulled from GHCR. Never build Docker images or the Vite bundle on the VPS.
- Compose `mem_limit`: postgres 1.5 GB, app 1.2 GB, caddy 128 MB. Postgres `shared_buffers=512MB`, `work_mem=8MB`.
- Docker json-file log rotation: `max-size: 10m`, `max-file: 3`.
- Unattended security upgrades; SSH key-only; firewall allows 22 (restricted), 80, 443 and the Tailscale interface.
- Disk alert at 75% used.

## Options considered
| Option | Why not chosen |
|---|---|
| TypeScript monolith (Next.js) | The owner prefers Python; JS needed for UI/extension only |
| Managed PaaS (Railway/Fly/Vercel + Supabase) | $25-50/month once past free tiers; more vendors |
| Serverless | Long-running syncs fit poorly; cold starts |
| Separate api and worker containers | Loads the embedding model twice on a 4 GB box; no benefit at this load |

## Consequences
- + ~$8-11/month all-in; one machine; no lock-in.
- - We own patching, backups and uptime (mitigated by guardrails above and ADR-002 monitoring).

## Revisit when
RAM > 80% sustained for a week, or p95 API latency > 500 ms while the worker is busy.
