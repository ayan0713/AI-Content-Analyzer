# Review response: Gemini ADR review (2026-12-15)

Reviewed: context-pack, ADR-001..004. Disposition by Claude; the owner accepts.

| # | Gemini point | Verdict | What changed |
|---|---|---|---|
| 1 | Worker fetching Instagram from a datacenter IP hits login walls | **Accept** | ADR-004: worker never fetches instagram.com/x.com; only outbound links |
| 2 | iOS share emits opaque `/share/reel/` links | **Accept, unverified** | ADR-004: Expand URL in the Shortcut; fallback identity by canonical URL, merged at export. Day-1 test |
| 3 | X refresh tokens rotate; races break sync | **Accept** | ADR-003: advisory lock, commit new tokens before calls, single X job lock, `reauth_required` alert. Note: 2 h access-token life is documented; rotation is widely reported but not stated in X's docs |
| 4 | No auth/CORS model | **Accept, chose Tailscale variant** | New ADR-006: UI private on Tailscale; only `POST /api/captures` (scoped bearer) and `/healthz` public |
| 5 | 4 GB RAM headroom; model loaded twice | **Accept, simpler fix** | ADR-001: API + worker in one `app` process (model loaded once), swap, off-box builds, mem limits, log rotation |
| 6 | HNSW unnecessary and hurts filtered recall | **Accept** | ADR-002: exact search; HNSW only past ~25k items or p95 > 200 ms |
| 7 | Silent backup failure | **Accept** | ADR-002: Healthchecks ping only after successful R2 upload |
| 8 | asyncpg vs psycopg breaks atomic enqueue | **Accept and go further** | ADR-003: psycopg v3 everywhere **and** a 5-min outbox sweeper, so durability no longer depends on atomic enqueue |
| 9 | 1-min heartbeat job bloats the jobs table | **Accept** | ADR-003: systemd timer + `/healthz`; prune succeeded jobs > 14 days |
| 10 | Nightly re-score could call the LLM | **Accept** | ADR-003: re-score is deterministic; plus a daily LLM budget guard |
| 11 | Upsert clobbering / data loss | **Accept** | ADR-004: monotonic merge policy; captures kept verbatim; user fields machine-proof |
| 12 | Uncanonicalised URL hashing | **Accept** | ADR-004: canonicalise first; date dropped from keys |
| 13 | One status mixes pipeline and triage | **Accept** | ADR-004: `processing_status` + `triage_status` |
| 14 | Lure links live in DMs; relative deadlines | **Accept** | ADR-004: "Attach link" in UI + second Shortcut; relative dates anchored to `published_at` (derived from shortcode) |
| 15 | Mojibake repair edge cases | **Accept** | ADR-004: per-leaf repair with ftfy fallback and tests |
| 16 | Model IDs unverified | **Resolved** | Verified: `claude-haiku-5-5`, `claude-sonnet-5-5`. Configurable via env |
| 17 | Bookmarks need a paid base plan? | **Resolved** | X pricing page: pay-per-use, "no contracts, subscriptions, or minimum spend"; bookmarks are owned reads at $0.001 ([X pricing](https://docs.x.com/x-api/getting-started/pricing.md)) |
| 18 | Instagram export upload endpoint | **Accept** | ADR-004: `POST /api/imports/instagram` with drag-and-drop |

## Not raised by Gemini, added by Claude
- Outbox sweeper (above) instead of relying solely on transactional enqueue.
- Instagram `published_at` derived from the shortcode, verified against all 259 saves.
- Daily LLM budget guard.
- Disk-usage alert at 75%.

## Day-1 spikes (before Phase 1 code)
1. SQLAlchemy (psycopg v3) + Procrastinate same-transaction enqueue.
2. iOS Shortcut Expand URL on 5 live Instagram share links.
3. X OAuth: refresh twice in a row and record whether the refresh token changes.
4. fastembed + Postgres + app under `mem_limit` on a CX23: measure RSS.
