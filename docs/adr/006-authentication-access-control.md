# ADR-006: Authentication and access control

- Status: proposed (new, from Gemini review 2026-12-15)
- Date: 2026-12-15
- Amended by: ADR-007 (laptop first, no public surface for now)

## Context
Public VPS. Clients: React UI (owner only), iOS Shortcut, Chrome extension, optional Muse MCP connector.
The capture endpoint must be reachable from the iPhone anywhere without friction; nothing else needs to be public.

## Decision
- **Private by default via Tailscale (free personal plan).** The UI, all read APIs, imports and admin endpoints listen
  only on the Tailscale interface. The owner's laptop and iPhone join the tailnet.
- **Public surface is exactly two routes**, served by Caddy on 443:
  - `POST /api/captures` - requires `Authorization: Bearer <token>`.
  - `GET /healthz` - returns only `ok`/`fail`.
- Capture tokens: 32 random bytes, shown once, stored as SHA-256 hashes, scope `capture:write` only, one per client
  (shortcut, extension, muse), revocable, `last_used_at` recorded. A capture token cannot read anything.
- Rate limit on `/api/captures`: 60 requests/min per token, 5 failed auths/min per IP then 15-min block (Caddy + app).
- Request size cap 2 MB (extension page snapshots are text, not images).
- CORS: no CORS on the private UI (same origin over Tailscale). `/api/captures` allows only the extension origin
  `chrome-extension://<our id>`; the Shortcut is not a browser and needs no CORS.
- Secrets (Anthropic key, X client secret, token encryption key, R2 keys) in a root-only `.env` on the VPS, never in the image or repo.
- X OAuth tokens encrypted at rest (AES-256-GCM, key from `.env`).

## Options considered
| Option | Why not chosen |
|---|---|
| Public UI with session-cookie login | More attack surface; must build and maintain login/CSRF |
| Cloudflare Access | Good, but adds a vendor and needs the domain on Cloudflare; Tailscale is simpler for one user |
| Everything behind Tailscale, including captures | iOS capture would fail whenever the VPN is off; too much friction |
| API key embedded in the React bundle | Public to anyone who loads the page |

## Consequences
- + Almost nothing is internet-facing; a leaked capture token can only add items.
- - The UI requires Tailscale on the device you read from (acceptable: two personal devices).
