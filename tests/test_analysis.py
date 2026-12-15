"""Analysis stage with a fake Claude client. No network calls; all data invented."""

import json
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from content_analyzer import analysis
from content_analyzer.analysis import (
    ANALYSIS_SCHEMA,
    AnalysisRefusedError,
    BudgetExceededError,
    analyze_item,
    build_input,
    cost_usd,
)
from content_analyzer.captures import ingest
from content_analyzer.config import Settings
from content_analyzer.contracts import CaptureEnvelope
from content_analyzer.models import Item, LlmUsage
from tests.conftest import needs_db
from tests.test_urls import fake_shortcode

SETTINGS = Settings(anthropic_api_key="test-key", llm_daily_budget_usd=0.50)


@dataclass
class Block:
    text: str
    type: str = "text"


@dataclass
class Usage:
    input_tokens: int = 400
    output_tokens: int = 120


@dataclass
class Response:
    content: list[Block]
    stop_reason: str = "end_turn"
    usage: Usage = field(default_factory=Usage)
    _request_id: str = "req_test"


class FakeMessages:
    def __init__(self, payload: dict[str, Any] | None = None, stop_reason: str = "end_turn"):
        self.payload = payload or {
            "summary": "An FDE internship program with applications open.",
            "topics": ["Internships", "FDE", "internships"],
            "relevance": 3,
            "suggested_action": "apply",
            "deadline": "2027-01-31",
            "deadline_is_explicit": True,
        }
        self.stop_reason = stop_reason
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Response:
        self.calls.append(kwargs)
        return Response([Block(json.dumps(self.payload))], stop_reason=self.stop_reason)


def test_schema_matches_pydantic_fields() -> None:
    assert set(ANALYSIS_SCHEMA["required"]) == set(analysis.Analysis.model_fields)


def test_cost_uses_haiku_prices() -> None:
    assert cost_usd(SETTINGS, 1_000_000, 1_000_000) == Decimal("0.60")


def make_item(session: Session, caption: str = "Applications open for the FDE program") -> Item:
    code = fake_shortcode(datetime(2026, 11, 2, tzinfo=UTC))
    r = ingest(
        session,
        CaptureEnvelope(
            capture_method="export",
            original_url=f"https://www.instagram.com/reel/{code}/",
            caption=caption,
            author_username="creator_one",
        ),
    )
    session.commit()
    return session.get_one(Item, r.item_id)


@pytest.mark.db
@needs_db
def test_analysis_fills_item_and_records_cost(session: Session) -> None:
    item = make_item(session)
    fake = FakeMessages()
    assert analyze_item(session, item, client=fake, settings=SETTINGS) is True
    session.commit()

    call = fake.calls[0]
    assert call["model"] == "claude-haiku-5-5"
    assert call["output_config"]["format"]["schema"] == ANALYSIS_SCHEMA
    assert "Published: 2026-11-02" in call["messages"][0]["content"]
    assert "2027 internship" in call["system"]

    session.refresh(item)
    assert item.relevance == 3
    assert item.suggested_action == "apply"
    assert item.topics == ["fde", "internships"]
    assert (item.expires_on, item.expires_on_source, item.expires_on_confidence) == (
        date(2027, 1, 31),
        "machine",
        "high",
    )
    usage = session.scalars(select(LlmUsage)).one()
    assert (usage.item_id, usage.input_tokens, usage.output_tokens) == (item.id, 400, 120)
    assert usage.cost_usd == Decimal("0.000100")


@pytest.mark.db
@needs_db
def test_unchanged_text_is_not_reanalysed(session: Session) -> None:
    item = make_item(session)
    fake = FakeMessages()
    analyze_item(session, item, client=fake, settings=SETTINGS)
    assert analyze_item(session, item, client=fake, settings=SETTINGS) is False
    assert len(fake.calls) == 1


@pytest.mark.db
@needs_db
def test_owner_deadline_is_never_overwritten(session: Session) -> None:
    item = make_item(session)
    session.execute(
        text(
            "UPDATE items SET expires_on = '2027-03-01', expires_on_source = 'user' WHERE id = :id"
        ),
        {"id": item.id},
    )
    session.commit()
    session.refresh(item)
    analyze_item(session, item, client=FakeMessages(), settings=SETTINGS)
    assert (item.expires_on, item.expires_on_source) == (date(2027, 3, 1), "user")


@pytest.mark.db
@needs_db
def test_budget_guard_stops_calls(session: Session) -> None:
    item = make_item(session)
    session.add(
        LlmUsage(
            purpose="triage",
            model="m",
            input_tokens=0,
            output_tokens=0,
            cost_usd=Decimal("0.50"),
        )
    )
    session.commit()
    fake = FakeMessages()
    with pytest.raises(BudgetExceededError):
        analyze_item(session, item, client=fake, settings=SETTINGS)
    assert fake.calls == []


@pytest.mark.db
@needs_db
def test_refusal_is_recorded_and_raised(session: Session) -> None:
    item = make_item(session)
    with pytest.raises(AnalysisRefusedError):
        analyze_item(session, item, client=FakeMessages(stop_reason="refusal"), settings=SETTINGS)
    assert session.scalar(select(func.count()).select_from(LlmUsage)) == 1


@pytest.mark.db
@needs_db
def test_no_key_means_skip(session: Session) -> None:
    item = make_item(session)
    assert analyze_item(session, item, settings=Settings(anthropic_api_key=None)) is False
    assert item.analyzed_at is None


@pytest.mark.db
@needs_db
def test_backfill_requeues_unanalysed_items(session: Session) -> None:
    item = make_item(session)
    session.execute(text("UPDATE items SET processing_status = 'processed'"))
    session.commit()
    assert analysis.queue_unanalyzed(session) == 1
    session.commit()
    session.refresh(item)
    assert item.processing_status == "discovered"


def test_build_input_mentions_lure_detection() -> None:
    item = Item(
        platform="instagram",
        canonical_url="u",
        caption='Comment "AI" and I\'ll send it',
        content_availability="lure",
        hashtags=["ai"],
    )
    data = build_input(item)
    assert "Caption detected as: lure" in data.text
    assert len(data.text_hash) == 32
