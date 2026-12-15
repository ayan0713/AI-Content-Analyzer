# ADR-005: Meta Muse is an optional helper, never a dependency

- Status: proposed
- Date: 2026-12-15

## Context
Muse (Meta's personal agent) is in Instagram DMs (US since 24 Nov 2026) and can sort saved posts into Collections.
No documented API lets an outside system read Muse's output or a user's saves. Custom MCP connectors are reported
by third parties but not verified for use from inside Instagram. The owner does not use Collections today.

## Decision
- The system works fully without Muse.
- Muse uses allowed: (a) the owner asks Muse about a thin Reel and pastes the answer into the item's enrichment field;
  (b) Phase 0/6 experiment: a tiny public MCP server exposing one tool `capture_item(url, note)` that calls our API.
  Adopt only if Muse inside Instagram can call it reliably.
- Not allowed: automating Muse, scraping Muse output, or depending on Muse-made Collections.

## Consequences
- + No exposure to undocumented, region-limited behaviour.
- - We forgo any video understanding Muse might offer, unless the connector experiment succeeds.

## Revisit when
Meta documents an export or API for Muse or for saved posts.
