"""Instagram account-export importer (ADR-004).

Reads `your_instagram_activity/saved/saved_posts.json` from the official export (zip or the json
itself) and sends every save through the capture service as `capture_method="export"`.

Verified format (2026): a list of
    {"timestamp": <save time, unix seconds>, "media": [],
     "label_values": [{"label": "URL", "value", "href"}, {"label": "Caption", "value"},
                      {"label": "Title", "value"}, {"title": "Hashtags", "dict": [...]},
                      {"title": "Owner", "dict": [...]}, {"title": "Brand partner", "dict": [...]}]}
Some entries repeat the Caption/Title pair; some have no caption. Meta double-encodes UTF-8, so
every string is repaired individually (never the whole file).

    python -m content_analyzer.importers.instagram path/to/export.zip [--dry-run]
"""

import argparse
import io
import json
import sys
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session

from content_analyzer.captures import ingest
from content_analyzer.contracts import CaptureEnvelope
from content_analyzer.urls import InvalidUrlError

SAVED_POSTS_SUFFIX = "saved/saved_posts.json"
MAX_JSON_BYTES = 50 * 1024 * 1024  # the real file is ~0.6 MB; refuse anything absurd


class ExportFormatError(ValueError):
    pass


def repair_text(value: str) -> str:
    """Undo Meta's double UTF-8 encoding for one string; leave correct strings unchanged.

    Mojibake like 'Iâ\\x80\\x99m' is UTF-8 bytes read as Latin-1. Re-encoding as Latin-1 and
    decoding as UTF-8 restores it. Correct text either has characters outside Latin-1 (encode
    fails) or is not valid UTF-8 once encoded (decode fails); either way the original is kept.
    """
    try:
        return value.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return value


def repair_tree(node: Any) -> Any:
    if isinstance(node, str):
        return repair_text(node)
    if isinstance(node, list):
        return [repair_tree(x) for x in node]
    if isinstance(node, dict):
        return {repair_text(k): repair_tree(v) for k, v in node.items()}
    return node


def load_saved_posts(data: bytes) -> list[dict[str, Any]]:
    """Accept the export zip or the saved_posts.json bytes; return repaired entries."""
    if zipfile.is_zipfile(io.BytesIO(data)):
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            members = [m for m in zf.infolist() if m.filename.endswith(SAVED_POSTS_SUFFIX)]
            if not members:
                raise ExportFormatError(
                    f"no {SAVED_POSTS_SUFFIX} in the zip (export 'Saved' as JSON)"
                )
            member = members[0]
            if member.file_size > MAX_JSON_BYTES:
                raise ExportFormatError("saved_posts.json is unexpectedly large")
            data = zf.read(member)
    try:
        parsed = json.loads(data)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ExportFormatError("not JSON; export Instagram data in JSON format") from exc
    if isinstance(parsed, dict):  # older exports wrapped the list
        parsed = parsed.get("saved_saved_media", parsed.get("saved_posts"))
    if not isinstance(parsed, list):
        raise ExportFormatError("expected a list of saved posts")
    return [repair_tree(e) for e in parsed if isinstance(e, dict)]


def entry_to_envelope(entry: dict[str, Any]) -> CaptureEnvelope:
    labels: dict[str, list[str]] = {}
    groups: dict[str, list[dict[str, Any]]] = {}
    for lv in entry.get("label_values", []):
        if "label" in lv:
            value = lv.get("href") or lv.get("value") or ""
            labels.setdefault(lv["label"], []).append(value)
        elif "title" in lv:
            groups[lv["title"]] = lv.get("dict", [])

    url = next(iter(labels.get("URL", [])), "")
    captions = [c for c in labels.get("Caption", []) + labels.get("Title", []) if c.strip()]
    caption = max(captions, key=len) if captions else None

    hashtags = [_first(g, "Name") for g in groups.get("Hashtags", [])]
    owner = groups.get("Owner", [{}])[0] if groups.get("Owner") else {}
    brand = groups.get("Brand partner", [{}])[0] if groups.get("Brand partner") else {}

    ts = entry.get("timestamp")
    captured_at = datetime.fromtimestamp(ts, tz=UTC) if isinstance(ts, int | float) else None

    return CaptureEnvelope(
        capture_method="export",
        original_url=url,
        captured_at=captured_at,
        raw_payload=entry,
        caption=caption,
        author_username=_first(owner, "Username"),
        author_name=_first(owner, "Name"),
        author_url=_first(owner, "URL"),
        hashtags=[h for h in hashtags if h],
        brand_partner=_first(brand, "Name") or _first(brand, "Username"),
    )


def _first(group: dict[str, Any], label: str) -> str | None:
    for kv in group.get("dict", []):
        if kv.get("label") == label and kv.get("value"):
            return str(kv["value"])
    return None


@dataclass
class ImportReport:
    total: int = 0
    created: int = 0
    merged: int = 0
    duplicate: int = 0
    failed: list[tuple[int, str]] = field(default_factory=list)

    def summary(self) -> str:
        return (
            f"{self.total} saves: {self.created} new, {self.merged} merged, "
            f"{self.duplicate} already imported, {len(self.failed)} failed"
        )


def import_entries(session: Session, entries: Iterable[dict[str, Any]]) -> ImportReport:
    """Ingest entries from `load_saved_posts` (already repaired), each in its own savepoint,
    so one bad entry never blocks the rest.

    The caller commits. Re-running the same export is safe: every save is a duplicate.
    """
    report = ImportReport()
    for index, entry in enumerate(entries):
        report.total += 1
        try:
            envelope = entry_to_envelope(entry)
            with session.begin_nested():
                result = ingest(session, envelope)
        except (ValidationError, InvalidUrlError) as exc:
            report.failed.append((index, type(exc).__name__))
            continue
        setattr(report, result.outcome, getattr(report, result.outcome) + 1)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="content_analyzer.importers.instagram")
    parser.add_argument("path", type=Path, help="export .zip or saved_posts.json")
    parser.add_argument("--dry-run", action="store_true", help="parse and report, write nothing")
    args = parser.parse_args(argv)

    entries = load_saved_posts(args.path.read_bytes())
    if args.dry_run:
        bad = 0
        for entry in entries:
            try:
                entry_to_envelope(entry)
            except ValidationError:
                bad += 1
        print(f"{len(entries)} saves parsed, {bad} unusable. Nothing written (dry run).")
        return 0

    from content_analyzer.db import get_sessionmaker

    with get_sessionmaker()() as session:
        report = import_entries(session, entries)
        session.commit()
    print(report.summary())
    for index, reason in report.failed[:20]:
        print(f"  entry {index}: {reason}")
    return 0 if not report.failed else 2


if __name__ == "__main__":
    sys.exit(main())
