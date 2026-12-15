"""Private read and triage API for the web inbox (ADR-006: reachable only over Tailscale).

Caddy exposes only POST /api/captures and GET /healthz publicly; everything here must stay on the
private interface.
"""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import ColumnElement, and_, case, func, nulls_last, or_, select
from sqlalchemy.orm import Session

from content_analyzer.analysis import spent_today
from content_analyzer.db import get_session
from content_analyzer.models import SUGGESTED_ACTIONS, Item

router = APIRouter(prefix="/api", tags=["inbox"])

View = Literal["inbox", "kept", "acted_on", "snoozed", "archived", "dismissed", "all"]
TriageStatus = Literal["inbox", "kept", "acted_on", "snoozed", "archived", "dismissed"]


class ItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    platform: str
    canonical_url: str
    item_type: str | None
    author_username: str | None
    author_name: str | None
    caption: str | None
    hashtags: list[str]
    summary: str | None
    topics: list[str]
    relevance: int | None
    suggested_action: str | None
    content_availability: str
    processing_status: str
    triage_status: str
    snoozed_until: datetime | None
    user_note: str | None
    expires_on: date | None
    expires_on_source: str | None
    expires_on_confidence: str | None
    published_at: datetime | None
    last_saved_at: datetime | None


class ItemPage(BaseModel):
    total: int
    items: list[ItemOut]


class ItemPatch(BaseModel):
    """Only the owner's fields. Send a field to change it; send null to clear it."""

    model_config = ConfigDict(extra="forbid")

    triage_status: TriageStatus | None = None
    snoozed_until: datetime | None = None
    user_note: str | None = Field(default=None, max_length=10_000)
    expires_on: date | None = None

    @model_validator(mode="after")
    def snooze_needs_a_date(self) -> "ItemPatch":
        if self.triage_status == "snoozed" and self.snoozed_until is None:
            raise ValueError("snoozed_until is required when snoozing")
        return self


class Stats(BaseModel):
    triage: dict[str, int]
    processing: dict[str, int]
    availability: dict[str, int]
    llm_spent_today_usd: Decimal


def view_filter(view: View, now: datetime) -> ColumnElement[bool] | None:
    if view == "all":
        return None
    if view == "inbox":
        # Snoozed items come back to the inbox when their time is up.
        return or_(
            Item.triage_status == "inbox",
            and_(Item.triage_status == "snoozed", Item.snoozed_until <= now),
        )
    if view == "snoozed":
        return and_(Item.triage_status == "snoozed", Item.snoozed_until > now)
    return Item.triage_status == view


def ranking(today: date) -> list[Any]:
    """Inbox order: live deadlines and relevant items first, expired items last."""
    expired = case((Item.expires_on < today, 1), else_=0)
    return [
        expired.asc(),
        func.coalesce(Item.relevance, 1).desc(),  # unanalysed items sit mid-list
        nulls_last(Item.expires_on.asc()),
        nulls_last(Item.last_saved_at.desc()),
        Item.id.desc(),
    ]


@router.get("/items")
def list_items(
    session: Annotated[Session, Depends(get_session)],
    view: View = "inbox",
    q: Annotated[str | None, Query(max_length=200)] = None,
    action: Annotated[str | None, Query()] = None,
    min_relevance: Annotated[int | None, Query(ge=0, le=3)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ItemPage:
    now = datetime.now(UTC)
    conditions: list[ColumnElement[bool]] = []
    vf = view_filter(view, now)
    if vf is not None:
        conditions.append(vf)
    if q:
        conditions.append(
            or_(
                Item.search_tsv.op("@@")(func.websearch_to_tsquery("english", q)),
                Item.summary.ilike(f"%{q}%"),
            )
        )
    if action:
        if action not in SUGGESTED_ACTIONS:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "unknown action")
        conditions.append(Item.suggested_action == action)
    if min_relevance is not None:
        conditions.append(Item.relevance >= min_relevance)

    total = session.scalar(select(func.count()).select_from(Item).where(*conditions)) or 0
    rows = session.scalars(
        select(Item).where(*conditions).order_by(*ranking(now.date())).limit(limit).offset(offset)
    ).all()
    return ItemPage(total=total, items=[ItemOut.model_validate(r) for r in rows])


@router.get("/items/{item_id}")
def get_item(item_id: int, session: Annotated[Session, Depends(get_session)]) -> ItemOut:
    item = session.get(Item, item_id)
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such item")
    return ItemOut.model_validate(item)


@router.patch("/items/{item_id}")
def update_item(
    item_id: int, patch: ItemPatch, session: Annotated[Session, Depends(get_session)]
) -> ItemOut:
    item = session.get(Item, item_id, with_for_update=True)
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such item")
    sent = patch.model_fields_set

    if "triage_status" in sent:
        if patch.triage_status is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "triage_status is required")
        item.triage_status = patch.triage_status
        item.snoozed_until = patch.snoozed_until if patch.triage_status == "snoozed" else None
    elif "snoozed_until" in sent and item.triage_status == "snoozed":
        if patch.snoozed_until is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "snoozed_until required")
        item.snoozed_until = patch.snoozed_until

    if "user_note" in sent:
        item.user_note = (patch.user_note or "").strip() or None

    if "expires_on" in sent:
        if patch.expires_on is None:  # cleared: the analysis may infer one again
            item.expires_on = None
            item.expires_on_source = None
            item.expires_on_confidence = None
        else:
            item.expires_on = patch.expires_on
            item.expires_on_source = "user"
            item.expires_on_confidence = "high"

    session.commit()
    session.refresh(item)
    return ItemOut.model_validate(item)


@router.get("/stats")
def stats(session: Annotated[Session, Depends(get_session)]) -> Stats:
    def counts(column: ColumnElement[str]) -> dict[str, int]:
        return {
            k: int(v) for k, v in session.execute(select(column, func.count()).group_by(column))
        }

    return Stats(
        triage=counts(Item.triage_status),  # type: ignore[arg-type]
        processing=counts(Item.processing_status),  # type: ignore[arg-type]
        availability=counts(Item.content_availability),  # type: ignore[arg-type]
        llm_spent_today_usd=spent_today(session),
    )
