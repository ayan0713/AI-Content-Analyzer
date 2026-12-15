# ADR-004: One ingestion API and CaptureEnvelope contract for every capture path

- Status: proposed (revised 2026-12-15 after Gemini review)
- Date: 2026-12-15
- Reviewed by: Gemini (2026-12-15); ChatGPT (pending)

## Context
Capture paths: Instagram export import, X API sync, Chrome extension, iOS Shortcut, optional Muse connector.
Each must produce the same normalised record, be idempotent, and never lose data if processing fails.

## Decision

### Contract
- Endpoint `POST /api/captures` with a `CaptureEnvelope` (Pydantic, `docs/contracts/capture_envelope.py`,
  field `envelope_version`). Importers and the X sync call the same service function in-process.
- Instagram export upload: `POST /api/imports/instagram` (zip or json), drag-and-drop in the UI.
- Required: `platform`, `capture_method`, `original_url`, `idempotency_key`, `raw_payload`.
- Persist first: raw capture + item upsert (+ enqueue attempt, ADR-003) in one transaction; respond 202.

### Identity and idempotency
- **Canonicalise before anything else:** lower-case host; `twitter.com`/`mobile.twitter.com` -> `x.com`;
  strip fragments and tracking params (`igsh`, `igshid`, `utm_*`, `s`, `t`, `si`, `fbclid`, `ref`); strip trailing slash variants;
  Instagram `/reels/` -> `/reel/`.
- Item identity: `(platform, platform_item_id)` (Instagram shortcode, tweet id) when known, else canonical URL.
- Idempotency keys use canonical values: `ig:export:<shortcode>`, `ig:share:<shortcode>`, `x:bm:<tweet_id>`,
  `ext:<sha256(canonical_url)>`. (Dropped the date suffix: the same save shared twice is one capture.)
- iOS Shortcut runs **Expand URL on the phone** before posting, so `instagram.com/share/...` redirect links resolve to a
  shortcode on the owner's own network. If no shortcode is found, the item is stored by canonical URL with
  `platform_item_id = null` and merged later when the monthly export supplies the shortcode for that URL.
  (UNVERIFIED: how often iOS emits `/share/` links; Day-1 test with live links.)
- `published_at` for Instagram is derived from the shortcode (media id >> 23 + Instagram epoch). Checked on the owner's
  export: every save timestamp is >= derived publish time.

### Merge policy (monotonic, no silent loss)
1. Every capture is kept verbatim in `captures`; the item is a merged view.
2. `content_availability` only upgrades: `none` < `thin` < `lure` < `rich` (a lure caption beats none; real content beats a lure).
3. Platform fields (caption, author, hashtags, published_at) fill nulls; a longer, richer value replaces a shorter one
   only if it came from a higher-trust source (export/API > extension > share).
4. **User-owned fields are never written by machines:** `triage_status`, user labels, notes, attached links,
   user-set `expires_on`.
5. Analysis and embedding are re-enqueued only if the text hash changed.

### Two status fields instead of one
- `processing_status` (machine-owned): `discovered, queued, processing, processed, needs_review, failed, source_unavailable`.
- `triage_status` (user-owned): `inbox, kept, acted_on, snoozed, archived, dismissed`. Background jobs never write it.

### Fetching
- The worker **never fetches instagram.com or x.com pages** (datacenter IPs hit login walls; and it is policy).
- It fetches only outbound links found in captions, tweets, notes or attached links (GitHub, job boards, articles),
  with robots.txt respected and a 1 req/2 s per-host limit.

### Lures and expiry
- `content_availability = lure` items get an **"Attach link"** action: paste a URL or note from the creator's DM in
  the web UI, or use a second iOS Shortcut "Attach to recent lure" that lists the 10 newest lure items and posts the link.
  Attached links are fetched and analysed; the item upgrades to `rich` if the page has content.
- `expires_on` extraction: absolute dates as written; relative phrases ("apply by Friday") anchored to `published_at`,
  never to save time; if neither is certain, `expires_on_confidence = low` and the UI shows it as "check deadline".

### Instagram export parsing
- Real format (verified on the owner's export): list of `{timestamp (save time), media: [], label_values: [...]}` with
  URL, Caption, Title, Hashtags, Owner (URL/Name/Username), Brand partner; duplicate Caption/Title pairs occur.
- Encoding repair **per JSON string leaf**: try `s.encode('latin-1').decode('utf-8')`; if that raises, use `ftfy.fix_text(s)`;
  never on whole files. Tests include 4-byte emoji, smart quotes and already-correct strings (must be unchanged).
- History scope: what the export contains (Jan-Dec 2026). No recovery of older saves.

## Implementation notes (PR 3, 2026-12-15)
- `idempotency_key` is optional in the envelope: when omitted the server derives it from the canonical URL
  (`ig:share:<shortcode>`, `ig:export:<shortcode>`, `x:bm:<tweet_id>`, `ig:ext:<shortcode>`, or
  `<method>:url:<sha256>` when no id is known). Clients such as the iOS Shortcut stay simple.
- Order-independent merge: each capture stores its normalised fields and source trust; the item's platform
  fields are rebuilt from all captures choosing by (trust, length, value). Tested over every permutation.
- An unexpanded `/share/` link cannot be matched to the export later (the export only has `/reel/` URLs), so
  the Shortcut's Expand URL step is required, not optional. Such items stay separate until that is solved.

## Consequences
- + Adding a capture path never touches the core; captures are never lost or clobbered; user decisions are safe from jobs.
- - Merge rules add code; covered by a property test (any order of the same captures yields the same item).
