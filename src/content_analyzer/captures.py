"""Capture service: persist first, then merge into the item (ADR-004).

Every capture path (API, Instagram import, X sync) calls `ingest` in-process. It never commits;
the caller owns the transaction, so a capture and its item update land together or not at all.

Merging is order-independent: the item's platform fields are rebuilt from all of its captures each
time, choosing by (source trust, value length, value). The same captures in any order give the
same item. User-owned fields (triage, notes, user-set expiry) are never touched here.
"""

import hashlib
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from content_analyzer.classify import best_availability, classify
from content_analyzer.contracts import SOURCE_TRUST, CaptureEnvelope, CaptureResult
from content_analyzer.models import Capture, Item
from content_analyzer.urls import CanonicalUrl, canonicalize, instagram_published_at

TEXT_FIELDS = ("caption", "author_username", "author_name", "author_url", "brand_partner")
ENVELOPE_FIELDS = {*TEXT_FIELDS, "hashtags", "published_at"}

_PLATFORM_PREFIX = {"instagram": "ig", "x": "x", "web": "web"}
_METHOD_PREFIX = {
    "export": "export",
    "share": "share",
    "extension": "ext",
    "x_api": "bm",
    "muse": "muse",
    "manual": "manual",
}
# Machine states that a changed caption sends back for re-analysis (ADR-004 merge rule 5).
_REPROCESS_FROM = {"processed", "needs_review", "failed"}


def default_idempotency_key(canon: CanonicalUrl, capture_method: str) -> str:
    """e.g. ig:export:<shortcode>, ig:share:<shortcode>, x:bm:<tweet_id>, ext:url:<sha256>."""
    method = _METHOD_PREFIX[capture_method]
    if canon.platform_item_id:
        return f"{_PLATFORM_PREFIX[canon.platform]}:{method}:{canon.platform_item_id}"
    digest = hashlib.sha256(canon.url.encode()).hexdigest()
    return f"{method}:url:{digest}"


def ingest(
    session: Session,
    envelope: CaptureEnvelope,
    *,
    capture_token_id: int | None = None,
    now: datetime | None = None,
) -> CaptureResult:
    now = now or datetime.now(UTC)
    canon = canonicalize(envelope.original_url)
    key = envelope.idempotency_key or default_idempotency_key(canon, envelope.capture_method)

    existing = session.execute(
        select(Capture.id, Capture.item_id).where(Capture.idempotency_key == key)
    ).first()
    if existing:
        return CaptureResult(item_id=existing.item_id, capture_id=existing.id, outcome="duplicate")

    item, created = _lock_or_create_item(session, canon)

    fields = envelope.model_dump(mode="json", include=ENVELOPE_FIELDS, exclude_none=True)
    capture_id = session.execute(
        pg_insert(Capture)
        .values(
            item_id=item.id,
            idempotency_key=key,
            platform=canon.platform,
            capture_method=envelope.capture_method,
            original_url=envelope.original_url,
            envelope_version=envelope.envelope_version,
            raw_payload=envelope.raw_payload,
            captured_at=envelope.captured_at or now,
            capture_token_id=capture_token_id,
            fields=fields,
            source_trust=SOURCE_TRUST[envelope.capture_method],
        )
        .on_conflict_do_nothing(index_elements=["idempotency_key"])
        .returning(Capture.id)
    ).scalar_one_or_none()
    if capture_id is None:  # lost a race with an identical concurrent capture
        return CaptureResult(item_id=item.id, capture_id=None, outcome="duplicate")

    rebuild_item(session, item, canon, now=now)
    return CaptureResult(
        item_id=item.id, capture_id=capture_id, outcome="created" if created else "merged"
    )


def _lock_or_create_item(session: Session, canon: CanonicalUrl) -> tuple[Item, bool]:
    inserted = session.execute(
        pg_insert(Item)
        .values(
            platform=canon.platform,
            platform_item_id=canon.platform_item_id,
            canonical_url=canon.url,
            item_type=canon.item_type,
        )
        .on_conflict_do_nothing()
        .returning(Item.id)
    ).scalar_one_or_none()

    if canon.platform_item_id:
        where = (Item.platform == canon.platform) & (
            Item.platform_item_id == canon.platform_item_id
        )
    else:
        where = (Item.platform == canon.platform) & (Item.canonical_url == canon.url)
    item = session.execute(
        select(Item).where(where).with_for_update().execution_options(populate_existing=True)
    ).scalar_one()
    return item, inserted is not None


def rebuild_item(session: Session, item: Item, canon: CanonicalUrl, *, now: datetime) -> None:
    captures = session.execute(
        select(Capture.fields, Capture.source_trust, Capture.captured_at).where(
            Capture.item_id == item.id
        )
    ).all()

    old_caption = item.caption
    for name in TEXT_FIELDS:
        value = _pick([(c.source_trust, c.fields.get(name)) for c in captures])
        if value is not None:
            setattr(item, name, value)

    tags: set[str] = set(item.hashtags or [])
    for c in captures:
        tags.update(_norm_tag(t) for t in c.fields.get("hashtags", []) if _norm_tag(t))
    item.hashtags = sorted(tags)

    published: datetime | None = None
    if canon.platform == "instagram" and item.platform_item_id:
        published = instagram_published_at(item.platform_item_id)
    if published is None:
        raw = _pick([(c.source_trust, c.fields.get("published_at")) for c in captures])
        published = datetime.fromisoformat(raw) if raw else None
    if published is not None:
        item.published_at = published

    saved_times = [c.captured_at for c in captures if c.captured_at is not None]
    if saved_times:
        item.first_saved_at = min(saved_times)
        item.last_saved_at = max(saved_times)

    if item.item_type is None and canon.item_type is not None:
        item.item_type = canon.item_type

    previous = item.content_availability
    item.content_availability = best_availability(
        previous, *(classify(c.fields.get("caption")) for c in captures)
    )

    if item.caption != old_caption and item.processing_status in _REPROCESS_FROM:
        item.processing_status = "discovered"
        item.processing_updated_at = now
    session.flush()


def _pick(candidates: list[tuple[int, Any]]) -> Any:
    """Highest trust, then longest, then lexically greatest: independent of capture order."""
    present = [(trust, len(str(v)), str(v), v) for trust, v in candidates if v not in (None, "")]
    if not present:
        return None
    return max(present)[3]


def _norm_tag(tag: str) -> str:
    return tag.strip().lstrip("#").lower()
