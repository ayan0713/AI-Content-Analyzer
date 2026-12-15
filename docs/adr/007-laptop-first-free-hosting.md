# ADR-007: Run on the owner's laptop first ($0), move to a server later

- Status: proposed (owner chose "Laptop now, $0" on 2026-12-15)
- Date: 2026-12-15
- Deciders: Owner (accepts), Claude (proposes)
- Amends: ADR-001 (host), ADR-006 (public capture route)

## Context
The owner asked to cut running costs to zero. Checked on 2026-12-15:

| Host | Monthly cost | Catch |
|---|---|---|
| Hetzner CX23 (ADR-001) | ~$6.50 | none, but not free |
| Google Cloud free e2-micro (us-central1) | ~$3.65 | the VM is free, its external IPv4 is billed (~$0.005/h); Cloud NAT instead costs more; 1 GB RAM |
| Oracle Cloud Always Free | $0 | idle instances (p95 CPU, network and A1 memory under 20% for 7 days) may be reclaimed, and this app is idle most of the time; A1 allowance was halved without notice in June 2026 |
| Owner's laptop | $0 | only runs while the laptop is on |

The Claude Haiku analysis costs about $0.05 for the whole 259-save history and cents per month after that
(prepaid credits, valid one year). Nothing else in the stack needs to be paid for.

## Decision
- Run the existing Docker Compose stack (Postgres + app) on the owner's laptop. No VPS, no Caddy, no domain.
- **Phone capture without a server:** an iOS Shortcut (share sheet) expands the shared URL and appends one line to a
  text file in iCloud Drive (`Shortcuts/content-inbox.txt`). The laptop syncs that file; Compose mounts the folder
  read-only, and a periodic job imports it every 5 minutes while the app runs. Saves made while the laptop is off are
  imported the next time it starts; nothing is lost.
- The inbox file is re-read in full each time. Captures use `capture_method="share"` and the default idempotency key,
  so re-reading is a no-op for lines already imported. The file is never written by the app.
- `POST /api/captures` keeps working on localhost (Chrome extension, curl), but nothing is exposed to the internet,
  so ADR-006's public surface is empty for now. Bearer tokens stay required on that route.
- X: capture with the Chrome extension when bookmarking; do not buy X API credits for now.
- Frontend uses plain CSS (no Tailwind/shadcn) to keep the dependency list short (amends ADR-001's frontend line).

## Options considered
See the table above. Google Cloud is the fallback when an always-on server is wanted (~$3.65/month: standard
persistent disk, standard network tier, us-central1, phone reaches it over Tailscale, no public routes).

## Consequences
- + $0/month to run; no server to patch; no internet-facing surface at all.
- + Moving to a server later reuses the same image and Compose file; only the inbox-file job is turned off and the
  Shortcut is switched to POST to the server over Tailscale.
- - The inbox is only readable on the laptop, and only while the stack is running.
- - Relies on iCloud Drive syncing the file to the laptop. On macOS, mark the Shortcuts folder "Keep Downloaded".
- - Unexpanded Instagram `/share/` links cannot be matched to the export (ADR-004 notes); the Shortcut must use
  Expand URL. Still to verify on a real phone (day-1 spike).

## Revisit when
The owner wants the inbox on the phone, or the laptop is off for long stretches and saves pile up unprocessed.
