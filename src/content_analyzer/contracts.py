"""CaptureEnvelope: the one input format for every capture path (ADR-004)."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

CaptureMethod = Literal["export", "share", "extension", "x_api", "muse", "manual"]

# Higher wins when captures disagree (ADR-004 merge rule 3): export/API > extension > share.
SOURCE_TRUST: dict[str, int] = {
    "export": 3,
    "x_api": 3,
    "extension": 2,
    "share": 1,
    "muse": 1,
    "manual": 1,
}


class CaptureEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    envelope_version: Literal[1] = 1
    capture_method: CaptureMethod
    original_url: str = Field(min_length=8, max_length=4096)
    # Optional: the server derives it from the canonical URL when omitted.
    idempotency_key: str | None = Field(default=None, max_length=512)
    captured_at: datetime | None = None
    raw_payload: dict[str, Any] = Field(default_factory=dict)

    # Normalised fields the client already knows. All optional.
    caption: str | None = Field(default=None, max_length=100_000)
    author_username: str | None = Field(default=None, max_length=200)
    author_name: str | None = Field(default=None, max_length=500)
    author_url: str | None = Field(default=None, max_length=2048)
    hashtags: list[str] = Field(default_factory=list, max_length=200)
    brand_partner: str | None = Field(default=None, max_length=500)
    published_at: datetime | None = None


class CaptureResult(BaseModel):
    item_id: int
    capture_id: int | None
    outcome: Literal["created", "merged", "duplicate"]
