"""Phone inbox file importer (ADR-007). All data invented."""

import json
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from content_analyzer.captures import ingest
from content_analyzer.contracts import CaptureEnvelope
from content_analyzer.importers.inbox_file import (
    MAX_FILE_BYTES,
    first_url,
    import_file,
    main,
    parse_line,
    read_lines,
)
from content_analyzer.models import Capture, Item
from tests.conftest import needs_db
from tests.test_urls import fake_shortcode

CHICAGO = timezone(timedelta(hours=-6))


def reel(n: int) -> str:
    code = fake_shortcode(datetime(2026, 3, 1, tzinfo=UTC) + timedelta(days=n))
    return f"https://www.instagram.com/reel/{code}/"


# ---------- parsing (no database) ----------


def test_parses_the_shortcut_format() -> None:
    line = parse_line(1, f"2026-12-15T12:47:58-06:00\t{reel(0)}\n")
    assert line is not None
    assert line.url == reel(0)
    assert line.saved_at == datetime(2026, 12, 15, 12, 47, 58, tzinfo=CHICAGO)


def test_parses_json_lines_and_bare_text() -> None:
    js = parse_line(
        1,
        json.dumps({"url": "https://x.com/someone/status/123", "saved_at": "2026-12-15T18:00:00Z"}),
    )
    assert js is not None
    assert js.url == "https://x.com/someone/status/123"
    assert js.saved_at == datetime(2026, 12, 15, 18, 0, tzinfo=UTC)

    shared = parse_line(2, "Great thread on evals (https://x.com/someone/status/456).")
    assert shared is not None
    assert shared.url == "https://x.com/someone/status/456"
    assert shared.saved_at is None


@pytest.mark.parametrize(
    "raw", ["", "   ", "# a comment https://example.com", "no link here", '{"url": 5}']
)
def test_skips_lines_without_a_link(raw: str) -> None:
    assert parse_line(1, raw) is None


def test_space_separated_timestamp() -> None:
    line = parse_line(1, f"2026-12-15T12:47:58-06:00 {reel(4)}")
    assert line is not None
    assert line.url == reel(4)
    assert line.saved_at == datetime(2026, 12, 15, 12, 47, 58, tzinfo=CHICAGO)


def test_bad_timestamp_keeps_the_link() -> None:
    line = parse_line(1, f"yesterday\t{reel(1)}")
    assert line is not None
    assert line.url == reel(1)
    assert line.saved_at is None


def test_naive_timestamp_is_treated_as_utc() -> None:
    line = parse_line(1, f"2026-12-15T10:00:00\t{reel(2)}")
    assert line is not None
    assert line.saved_at == datetime(2026, 12, 15, 10, 0, tzinfo=UTC)


def test_first_url_strips_trailing_punctuation() -> None:
    assert first_url("see https://example.com/a?b=1, thanks") == "https://example.com/a?b=1"


def test_refuses_huge_files(tmp_path: Path) -> None:
    big = tmp_path / "inbox.txt"
    big.write_bytes(b"x" * (MAX_FILE_BYTES + 1))
    with pytest.raises(ValueError, match="refusing"):
        read_lines(big)


def test_reads_bom_and_crlf(tmp_path: Path) -> None:
    f = tmp_path / "inbox.txt"
    f.write_bytes(b"\xef\xbb\xbf" + f"2026-12-15T12:00:00-06:00\t{reel(3)}\r\n".encode())
    lines = read_lines(f)
    assert lines == [f"2026-12-15T12:00:00-06:00\t{reel(3)}"]


# ---------- import (database) ----------


def count(session: Session, model: type) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


@pytest.mark.db
@needs_db
def test_import_is_idempotent_and_merges_with_the_export(session: Session, tmp_path: Path) -> None:
    # One reel already came from the Instagram export.
    ingest(
        session,
        CaptureEnvelope(capture_method="export", original_url=reel(10), caption="from export"),
    )
    session.commit()

    f = tmp_path / "content-inbox.txt"
    f.write_text(
        "\n".join(
            [
                f"2026-12-15T12:00:00-06:00\t{reel(10)}",  # same reel, now shared from the phone
                f"2026-12-15T12:05:00-06:00\t{reel(11)}",
                "",
                "https://x.com/someone/status/789",
                "not a link",
                "2026-12-15T12:10:00-06:00\thttps:///no-host",  # a link with no host
            ]
        )
    )

    first = import_file(session, f)
    session.commit()
    assert (first.created, first.merged, first.duplicate, first.skipped) == (2, 1, 0, 2)
    assert len(first.failed) == 1
    assert count(session, Item) == 3

    new_reel = session.scalars(select(Item).where(Item.canonical_url == reel(11))).one()
    assert new_reel.last_saved_at == datetime(2026, 12, 15, 18, 5, tzinfo=UTC)
    assert new_reel.processing_status == "discovered"  # the sweeper picks it up
    capture = session.scalars(select(Capture).where(Capture.item_id == new_reel.id)).one()
    assert capture.capture_method == "share"
    assert capture.raw_payload["source"] == "inbox_file"

    # Re-reading the whole file changes nothing.
    captures_before = count(session, Capture)
    again = import_file(session, f)
    session.commit()
    assert (again.created, again.merged, again.duplicate) == (0, 0, 3)
    assert count(session, Capture) == captures_before


@pytest.mark.db
@needs_db
def test_missing_file_is_not_an_error(session: Session, tmp_path: Path) -> None:
    report = import_file(session, tmp_path / "not-there.txt")
    assert report.lines == 0


@pytest.mark.db
@needs_db
def test_cli(session: Session, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    f = tmp_path / "inbox.txt"
    f.write_text(f"{reel(20)}\n{reel(21)}\n")
    assert main([str(f), "--dry-run"]) == 0
    assert "2 with a link" in capsys.readouterr().out
    assert count(session, Item) == 0
    assert main([str(f)]) == 0
    assert "2 new" in capsys.readouterr().out


@pytest.mark.db
@needs_db
def test_worker_task_imports_when_configured(
    session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from content_analyzer.config import get_settings
    from content_analyzer.worker import import_inbox_file

    f = tmp_path / "inbox.txt"
    f.write_text(f"{reel(30)}\n")
    monkeypatch.setattr(get_settings(), "inbox_file", None)
    assert asyncio_run(import_inbox_file(timestamp=0)) == "disabled"
    monkeypatch.setattr(get_settings(), "inbox_file", f)
    assert asyncio_run(import_inbox_file(timestamp=0)).startswith("1 lines: 1 new")
    assert count(session, Item) == 1


def asyncio_run(coro):  # type: ignore[no-untyped-def]
    import asyncio

    return asyncio.run(coro)
