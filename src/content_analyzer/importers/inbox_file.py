"""Phone inbox file importer (ADR-007).

The iOS Shortcut appends one line per save to a text file in iCloud Drive; iCloud syncs it to the
laptop and the worker imports it every few minutes. Accepted line formats:

    2026-12-15T12:47:58-06:00 https://www.instagram.com/reel/ABC/    (what the Shortcut writes;
                                                                     space or tab between)
    {"url": "https://x.com/a/status/1", "saved_at": "2026-12-15T12:47:58-06:00"}
    any text containing a link https://...                               (first link is used)

Blank lines and lines starting with '#' are skipped. The app never writes to the file. It is
re-read in full each time; every line becomes a `share` capture with the default idempotency key,
so lines already imported come back as duplicates and change nothing.

    python -m content_analyzer.importers.inbox_file path/to/content-inbox.txt [--dry-run]
"""

import argparse
import json
import logging
import re
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy.orm import Session

from content_analyzer.captures import ingest
from content_analyzer.contracts import CaptureEnvelope
from content_analyzer.urls import InvalidUrlError

log = logging.getLogger(__name__)

MAX_FILE_BYTES = 5 * 1024 * 1024  # ~40,000 saves; refuse anything absurd
URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
TRAILING_PUNCT = ".,;:!?)]}»”’"


@dataclass(frozen=True)
class InboxLine:
    line_no: int
    url: str
    saved_at: datetime | None


@dataclass
class InboxReport:
    lines: int = 0
    created: int = 0
    merged: int = 0
    duplicate: int = 0
    skipped: int = 0  # blank, comment, or no link
    failed: list[tuple[int, str]] = field(default_factory=list)

    def summary(self) -> str:
        return (
            f"{self.lines} lines: {self.created} new, {self.merged} merged, "
            f"{self.duplicate} already imported, {self.skipped} skipped, {len(self.failed)} failed"
        )


def parse_time(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def first_url(text: str) -> str | None:
    match = URL_RE.search(text)
    return match.group(0).rstrip(TRAILING_PUNCT) if match else None


def parse_line(line_no: int, raw: str) -> InboxLine | None:
    """One line of the inbox file, or None when it holds no link."""
    line = raw.strip()
    if not line or line.startswith("#"):
        return None

    if line.startswith("{"):
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            obj = None
        if isinstance(obj, dict):
            url = obj.get("url") or obj.get("original_url")
            if isinstance(url, str) and (found := first_url(url)):
                return InboxLine(line_no, found, parse_time(obj.get("saved_at")))
            return None

    saved_at = None
    head, *rest = line.split(None, 1)  # an ISO timestamp never contains whitespace
    if rest and (when := parse_time(head)):
        saved_at, line = when, rest[0]
    url = first_url(line)
    return InboxLine(line_no, url, saved_at) if url else None


def read_lines(path: Path) -> list[str]:
    size = path.stat().st_size
    if size > MAX_FILE_BYTES:
        raise ValueError(f"{path} is {size} bytes; refusing anything over {MAX_FILE_BYTES}")
    return path.read_bytes().decode("utf-8-sig", errors="replace").splitlines()


def import_lines(session: Session, lines: list[str]) -> InboxReport:
    """Ingest each line in its own savepoint, so one bad line never blocks the rest.

    The caller commits.
    """
    report = InboxReport()
    for line_no, raw in enumerate(lines, start=1):
        report.lines += 1
        parsed = parse_line(line_no, raw)
        if parsed is None:
            report.skipped += 1
            continue
        try:
            envelope = CaptureEnvelope(
                capture_method="share",
                original_url=parsed.url,
                captured_at=parsed.saved_at,
                raw_payload={"source": "inbox_file", "line": raw.strip()[:2000]},
            )
            with session.begin_nested():
                result = ingest(session, envelope)
        except (ValidationError, InvalidUrlError) as exc:
            report.failed.append((line_no, type(exc).__name__))
            continue
        setattr(report, result.outcome, getattr(report, result.outcome) + 1)
    return report


def import_file(session: Session, path: Path) -> InboxReport:
    """Import the inbox file if it exists. A missing file is normal (nothing saved yet)."""
    if not path.is_file():
        return InboxReport()
    return import_lines(session, read_lines(path))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="content_analyzer.importers.inbox_file")
    parser.add_argument("path", type=Path, help="the text file the iOS Shortcut appends to")
    parser.add_argument("--dry-run", action="store_true", help="parse and report, write nothing")
    args = parser.parse_args(argv)

    lines = read_lines(args.path)
    if args.dry_run:
        parsed = [p for n, raw in enumerate(lines, start=1) if (p := parse_line(n, raw))]
        print(f"{len(lines)} lines, {len(parsed)} with a link. Nothing written (dry run).")
        return 0

    from content_analyzer.db import get_sessionmaker

    with get_sessionmaker()() as session:
        report = import_lines(session, lines)
        session.commit()
    print(report.summary())
    for line_no, reason in report.failed[:20]:
        print(f"  line {line_no}: {reason}")
    return 0 if not report.failed else 2


if __name__ == "__main__":
    sys.exit(main())
