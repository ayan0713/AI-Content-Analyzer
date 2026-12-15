# ADR-002: Self-hosted Postgres 16 + pgvector as the only datastore

- Status: proposed (revised 2026-12-15 after Gemini review)
- Date: 2026-12-15
- Reviewed by: Gemini (2026-12-15); ChatGPT (pending)

## Context
Need relational data, JSONB raw payloads, full-text search, vector search and a job queue. Scale: < 10,000 items for years.

## Decision
- Postgres 16 + pgvector (>= 0.8) in Docker on the VPS, named volume.
- Full-text search: `tsvector` + GIN.
- Vector search: **no ANN index at launch.** Exact cosine distance (`<=>`) over the filtered set; at < 10k rows x 384 dims
  (~15 MB) this is a few ms with 100% recall and no filtered-search recall loss. Add HNSW (with `hnsw.iterative_scan`)
  only when p95 search > 200 ms or the corpus passes ~25k items.
- Embeddings: local `fastembed`, `BAAI/bge-small-en-v1.5`, 384 dims -> `vector(384)`, loaded once in the `app` process.
- Backups: nightly `pg_dump -Fc`, encrypted with `age`, uploaded to Cloudflare R2 free tier; keep 30 daily + 12 monthly.
  **A Healthchecks.io check is pinged only after a successful upload**; a missed ping alerts within 26 h.
  Quarterly restore drill into a scratch container, logged in `docs/runbooks/restore.md`.

## Options considered
| Option | Why not chosen |
|---|---|
| Supabase / Neon managed | ~$25/month past free tier |
| SQLite + sqlite-vec | Weaker concurrent writes; no mature Postgres-queue equivalent |
| Dedicated vector DB | Second store; pointless at this scale |
| HNSW from day one | Wastes RAM; filtered queries can lose recall; no speed need |

## Consequences
- + One store, hybrid search in one SQL query, $0, exact recall.
- - We manage upgrades and backups; restore drill is mandatory.
