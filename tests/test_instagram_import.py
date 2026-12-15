"""Instagram export importer. All entries are invented and shaped like the real 2026 export."""

import io
import json
import zipfile
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from content_analyzer.importers.instagram import (
    ExportFormatError,
    entry_to_envelope,
    import_entries,
    load_saved_posts,
    repair_text,
)
from content_analyzer.models import Capture, Item
from tests.conftest import needs_db
from tests.test_urls import fake_shortcode


def mojibake(s: str) -> str:
    """What Meta's export does to non-ASCII text."""
    return s.encode("utf-8").decode("latin-1")


def entry(
    code: str,
    *,
    caption: str | None = "A short caption",
    saved: int = 1_780_000_000,
    duplicate_caption: bool = False,
    hashtags: tuple[str, ...] = ("ai", "career"),
    brand: str | None = None,
) -> dict[str, Any]:
    url = f"https://www.instagram.com/reel/{code}/"
    lvs: list[dict[str, Any]] = [{"label": "URL", "value": url, "href": url}]
    if caption is not None:
        for _ in range(2 if duplicate_caption else 1):
            lvs += [{"label": "Caption", "value": caption}, {"label": "Title", "value": ""}]
    lvs.append(
        {
            "title": "Hashtags",
            "dict": [{"dict": [{"label": "Name", "value": h}], "title": ""} for h in hashtags],
        }
    )
    lvs.append(
        {
            "title": "Owner",
            "dict": [
                {
                    "dict": [
                        {"label": "URL", "value": "https://www.instagram.com/creator_one"},
                        {"label": "Name", "value": mojibake("Créateur One")},
                        {"label": "Username", "value": "creator_one"},
                    ],
                    "title": "",
                }
            ],
        }
    )
    brand_dict = (
        [{"dict": [{"label": "Name", "value": brand}], "title": ""}] if brand is not None else []
    )
    lvs.append({"title": "Brand partner", "dict": brand_dict})
    return {"timestamp": saved, "media": [], "label_values": lvs}


CODE_A = fake_shortcode(datetime(2026, 4, 1, tzinfo=UTC))
CODE_B = fake_shortcode(datetime(2026, 4, 2, tzinfo=UTC))


# ---------- encoding repair ----------


@pytest.mark.parametrize(
    "text",
    ["I’m “quoted” — dash", "emoji 🚀🤖 and 4-byte 𝔸", "café naïve", "plain ascii"],
)
def test_repair_reverses_meta_mojibake(text: str) -> None:
    assert repair_text(mojibake(text)) == text


@pytest.mark.parametrize("text", ["I’m fine", "🚀 launch", "café", "naïve résumé", "ascii"])
def test_repair_leaves_correct_text_unchanged(text: str) -> None:
    assert repair_text(text) == text


# ---------- parsing ----------


def test_entry_to_envelope_reads_every_field() -> None:
    env = entry_to_envelope(
        load_saved_posts(json.dumps([entry(CODE_A, caption=mojibake("Comment “AI” 🚀"))]).encode())[
            0
        ]
    )
    assert env.capture_method == "export"
    assert env.original_url == f"https://www.instagram.com/reel/{CODE_A}/"
    assert env.caption == "Comment “AI” 🚀"
    assert env.author_username == "creator_one"
    assert env.author_name == "Créateur One"
    assert env.hashtags == ["ai", "career"]
    assert env.captured_at == datetime.fromtimestamp(1_780_000_000, tz=UTC)
    assert env.brand_partner is None


def test_duplicate_caption_pairs_and_missing_caption() -> None:
    dup = entry_to_envelope(entry(CODE_A, caption="Same text", duplicate_caption=True))
    assert dup.caption == "Same text"
    none = entry_to_envelope(entry(CODE_A, caption=None))
    assert none.caption is None


def test_brand_partner() -> None:
    assert entry_to_envelope(entry(CODE_A, brand="SomeBrand")).brand_partner == "SomeBrand"


def test_load_from_zip_and_reject_wrong_files() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("your_instagram_activity/saved/saved_posts.json", json.dumps([entry(CODE_A)]))
    assert len(load_saved_posts(buf.getvalue())) == 1

    empty = io.BytesIO()
    with zipfile.ZipFile(empty, "w") as zf:
        zf.writestr("your_instagram_activity/likes/liked_posts.json", "[]")
    with pytest.raises(ExportFormatError):
        load_saved_posts(empty.getvalue())
    with pytest.raises(ExportFormatError):
        load_saved_posts(b"<html>not json</html>")


# ---------- import into the database ----------


@pytest.mark.db
@needs_db
def test_import_creates_items_and_is_rerunnable(session: Session) -> None:
    raw = [
        entry(CODE_A, caption='Comment "GUIDE" and I\'ll send it'),
        entry(CODE_B, caption="A short caption"),
        {"timestamp": 1, "media": [], "label_values": []},  # no URL: reported, not fatal
    ]
    entries = load_saved_posts(json.dumps(raw).encode())
    first = import_entries(session, entries)
    session.commit()
    assert (first.total, first.created, first.merged, first.duplicate) == (3, 2, 0, 0)
    assert first.failed == [(2, "ValidationError")]

    again = import_entries(session, entries)
    session.commit()
    assert (again.created, again.duplicate) == (0, 2)
    assert session.scalar(select(func.count()).select_from(Item)) == 2
    assert session.scalar(select(func.count()).select_from(Capture)) == 2

    lure = session.scalars(select(Item).where(Item.platform_item_id == CODE_A)).one()
    assert lure.content_availability == "lure"
    assert lure.published_at == datetime(2026, 4, 1, tzinfo=UTC)
    assert lure.author_name == "Créateur One"


@pytest.mark.db
@needs_db
def test_export_merges_with_an_earlier_share(session: Session) -> None:
    from content_analyzer.captures import ingest
    from content_analyzer.contracts import CaptureEnvelope

    shared = ingest(
        session,
        CaptureEnvelope(
            capture_method="share",
            original_url=f"https://instagram.com/reels/{CODE_A}?igsh=abc",
        ),
    )
    report = import_entries(session, [entry(CODE_A)])
    session.commit()
    assert report.merged == 1
    item = session.get_one(Item, shared.item_id)
    assert item.caption == "A short caption"
    assert item.author_username == "creator_one"
