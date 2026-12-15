"""AI analysis stage: one Claude Haiku call per item (ADR-003, ADR-004).

Produces a short summary, topics, relevance to the owner's goals (0-3), a suggested action and any
deadline. Rules:
- Structured output via `output_config.format` (JSON schema), validated again with Pydantic.
- Daily budget guard: if today's spend (UTC) reached LLM_DAILY_BUDGET_USD, the item is left
  `queued` and retried by the sweeper after midnight. Every call is recorded in `llm_usage`.
- Skipped when the analysed text has not changed since the last analysis (merge rule 5).
- Never overwrites a deadline the owner set (`expires_on_source = 'user'`).
- Relative deadlines ("apply by Friday") are resolved against the post's publish date, not today.

    python -m content_analyzer.analysis backfill   # re-queue items processed without analysis
"""

import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, Literal, Protocol, cast

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from content_analyzer.config import Settings, get_settings
from content_analyzer.models import Item, LlmUsage

log = logging.getLogger(__name__)

PROMPT_VERSION = 1
MAX_TOKENS = 2048  # Haiku 5.5 thinks adaptively; leave room for thinking plus ~200 tokens of JSON


class BudgetExceededError(Exception):
    """Today's LLM budget is spent. Not a failure: the item waits for tomorrow."""


class AnalysisRefusedError(Exception):
    """The model declined; the item goes to needs_review instead of retrying."""


class Analysis(BaseModel):
    summary: str = Field(description="One or two plain sentences: what the post actually offers.")
    topics: list[str] = Field(description="1-5 short lowercase topics.")
    relevance: int = Field(ge=0, le=3)
    suggested_action: Literal["apply", "build", "learn", "read", "get_link", "none"]
    deadline: date | None = None
    deadline_is_explicit: bool = False


ANALYSIS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "topics": {"type": "array", "items": {"type": "string"}},
        "relevance": {"type": "integer", "enum": [0, 1, 2, 3]},
        "suggested_action": {
            "type": "string",
            "enum": ["apply", "build", "learn", "read", "get_link", "none"],
        },
        "deadline": {"type": ["string", "null"], "description": "YYYY-MM-DD or null"},
        "deadline_is_explicit": {"type": "boolean"},
    },
    "required": [
        "summary",
        "topics",
        "relevance",
        "suggested_action",
        "deadline",
        "deadline_is_explicit",
    ],
    "additionalProperties": False,
}

SYSTEM_PROMPT = """\
You triage social-media posts that one person saved, so they can act on the few that matter.

Their goals: {goals}

For the post you are given, return JSON with:
- summary: one or two plain sentences on what the post actually offers (a resource, an
  opportunity, a technique, an opinion). If the caption only says to comment for a DM and reveals
  nothing else, say so plainly.
- topics: 1-5 short lowercase topics, for example "claude code", "rag", "internships".
- relevance to their goals: 0 unrelated, 1 loosely related, 2 useful, 3 directly actionable now
  (an open application, a program, or a resource squarely on their path).
- suggested_action: apply (an opening or program), build (a project idea or tool to try),
  learn (a course, roadmap or tutorial), read (an article or paper), get_link (the content is only
  available by commenting or DM, so they must fetch the link first), none.
- deadline: a date by which they must act, as YYYY-MM-DD, or null. Resolve relative phrases such
  as "by Friday" against the post's publish date, not today. Set deadline_is_explicit to true only
  if the caption states a calendar date.

Judge only from the text given. Do not invent links, programs or dates."""


class MessagesClient(Protocol):
    def create(self, **kwargs: Any) -> Any: ...


@dataclass
class AnalysisInput:
    text: str
    text_hash: bytes


def build_input(item: Item) -> AnalysisInput:
    published = item.published_at.date().isoformat() if item.published_at else "unknown"
    parts = [
        f"Platform: {item.platform}",
        f"Published: {published}",
        f"Creator: {item.author_username or item.author_name or 'unknown'}",
        f"Hashtags: {', '.join(item.hashtags) if item.hashtags else 'none'}",
        f"Caption detected as: {item.content_availability}",
        "Caption:",
        item.caption or "(no caption)",
    ]
    if item.user_note:
        parts += ["Owner's note:", item.user_note]
    text = "\n".join(parts)
    digest = hashlib.sha256(f"v{PROMPT_VERSION}\n{text}".encode()).digest()
    return AnalysisInput(text=text, text_hash=digest)


def spent_today(session: Session) -> Decimal:
    start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    total = session.scalar(
        select(func.coalesce(func.sum(LlmUsage.cost_usd), 0)).where(LlmUsage.created_at >= start)
    )
    return Decimal(total or 0)


def cost_usd(settings: Settings, input_tokens: int, output_tokens: int) -> Decimal:
    per_million = Decimal(1_000_000)
    return (
        Decimal(str(settings.llm_triage_input_price)) * input_tokens
        + Decimal(str(settings.llm_triage_output_price)) * output_tokens
    ) / per_million


def make_client(settings: Settings) -> MessagesClient | None:
    if not settings.anthropic_api_key:
        return None
    import anthropic

    messages = anthropic.Anthropic(api_key=settings.anthropic_api_key, max_retries=3).messages
    return cast(MessagesClient, messages)


def analyze_item(
    session: Session,
    item: Item,
    *,
    client: MessagesClient | None = None,
    settings: Settings | None = None,
) -> bool:
    """Analyse one item. Returns False if skipped (no key, or text unchanged)."""
    settings = settings or get_settings()
    client = client or make_client(settings)
    if client is None:
        log.info("ANTHROPIC_API_KEY not set; skipping analysis of item %s", item.id)
        return False

    data = build_input(item)
    if item.analyzed_at is not None and item.text_hash == data.text_hash:
        return False

    if spent_today(session) >= Decimal(str(settings.llm_daily_budget_usd)):
        raise BudgetExceededError

    response = client.create(
        model=settings.llm_model_triage,
        max_tokens=MAX_TOKENS,
        system=SYSTEM_PROMPT.format(goals=settings.owner_goals),
        messages=[{"role": "user", "content": data.text}],
        output_config={
            "effort": "low",
            "format": {"type": "json_schema", "schema": ANALYSIS_SCHEMA},
        },
    )

    usage = response.usage
    session.add(
        LlmUsage(
            purpose="triage",
            model=settings.llm_model_triage,
            item_id=item.id,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cost_usd=cost_usd(settings, usage.input_tokens, usage.output_tokens),
            request_id=getattr(response, "_request_id", None),
        )
    )
    session.flush()  # the spend is recorded even if parsing fails below

    if response.stop_reason == "refusal":
        raise AnalysisRefusedError(str(getattr(response, "stop_details", "")))
    if response.stop_reason == "max_tokens":
        raise RuntimeError("analysis hit max_tokens")  # retried by the job

    text = next(b.text for b in response.content if b.type == "text")
    try:
        result = Analysis.model_validate(json.loads(text))
    except (json.JSONDecodeError, ValidationError) as exc:
        raise RuntimeError(f"invalid analysis JSON: {exc}") from exc

    apply_analysis(item, result, model=settings.llm_model_triage, text_hash=data.text_hash)
    session.flush()
    return True


def apply_analysis(item: Item, result: Analysis, *, model: str, text_hash: bytes) -> None:
    item.summary = result.summary.strip()
    item.topics = sorted({t.strip().lower() for t in result.topics if t.strip()})[:5]
    item.relevance = result.relevance
    item.suggested_action = result.suggested_action
    item.analysis = {**result.model_dump(mode="json"), "prompt_version": PROMPT_VERSION}
    item.analysis_model = model
    item.analyzed_at = datetime.now(UTC)
    item.text_hash = text_hash

    if item.expires_on_source != "user":  # never touch a deadline the owner set
        if result.deadline is not None:
            item.expires_on = result.deadline
            item.expires_on_source = "machine"
            item.expires_on_confidence = "high" if result.deadline_is_explicit else "low"
        elif item.expires_on_source == "machine":
            item.expires_on = None
            item.expires_on_source = None
            item.expires_on_confidence = None


def queue_unanalyzed(session: Session) -> int:
    """Send processed items that were never analysed (e.g. no API key at the time) back."""
    from sqlalchemy import text

    result = session.execute(
        text(
            "UPDATE items SET processing_status = 'discovered', processing_updated_at = now()"
            " WHERE analyzed_at IS NULL AND processing_status IN ('processed', 'failed')"
        )
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="content_analyzer.analysis")
    parser.add_argument("command", choices=["backfill"])
    parser.parse_args(argv)
    from content_analyzer.db import get_sessionmaker

    with get_sessionmaker()() as session:
        n = queue_unanalyzed(session)
        session.commit()
    print(f"{n} items queued for analysis; the worker picks them up within 5 minutes.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
