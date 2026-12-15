"""Capture service and POST /api/captures against a real Postgres. All data is invented."""

import itertools
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from content_analyzer.auth import hash_token, new_token
from content_analyzer.captures import ingest
from content_analyzer.contracts import CaptureEnvelope
from content_analyzer.main import create_app
from content_analyzer.models import Capture, CaptureToken, Item
from tests.conftest import needs_db
from tests.test_urls import fake_shortcode

pytestmark = [pytest.mark.db, needs_db]

POSTED = datetime(2026, 5, 1, 12, 0, tzinfo=UTC)
CODE = fake_shortcode(POSTED)
REEL = f"https://www.instagram.com/reel/{CODE}/"
LURE = 'Comment "GUIDE" and I\'ll send you the guide'
RICH = "How I prepared for forward deployed engineer interviews. " * 10


def env(**kw: Any) -> CaptureEnvelope:
    base: dict[str, Any] = {"capture_method": "export", "original_url": REEL}
    base.update(kw)
    return CaptureEnvelope(**base)


def item_count(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(Item)) or 0


def test_first_capture_creates_item(session: Session) -> None:
    result = ingest(
        session,
        env(
            caption=LURE,
            author_username="creator_one",
            hashtags=["#AI", "career"],
            captured_at=datetime(2026, 5, 2, tzinfo=UTC),
        ),
    )
    session.commit()
    assert result.outcome == "created"
    item = session.get_one(Item, result.item_id)
    assert item.platform == "instagram"
    assert item.platform_item_id == CODE
    assert item.item_type == "reel"
    assert item.content_availability == "lure"
    assert item.processing_status == "discovered"
    assert item.triage_status == "inbox"
    assert item.hashtags == ["ai", "career"]
    assert item.published_at == POSTED
    assert item.first_saved_at == datetime(2026, 5, 2, tzinfo=UTC)


def test_same_capture_twice_is_a_duplicate(session: Session) -> None:
    first = ingest(session, env(caption=LURE))
    second = ingest(session, env(caption=LURE))
    session.commit()
    assert second.outcome == "duplicate"
    assert second.item_id == first.item_id
    assert session.scalar(select(func.count()).select_from(Capture)) == 1


def test_share_and_export_of_same_post_merge_into_one_item(session: Session) -> None:
    share = ingest(session, env(capture_method="share", original_url=REEL + "?igsh=abc"))
    export = ingest(session, env(caption=LURE, author_username="creator_one"))
    session.commit()
    assert share.outcome == "created"
    assert export.outcome == "merged"
    assert export.item_id == share.item_id
    assert item_count(session) == 1


def test_higher_trust_caption_wins_and_availability_never_drops(session: Session) -> None:
    ingest(session, env(capture_method="extension", caption=RICH))
    ingest(session, env(caption=LURE))
    session.commit()
    item = session.scalars(select(Item)).one()
    assert item.caption == LURE  # export outranks the extension (ADR-004 rule 3)
    assert item.content_availability == "rich"  # but availability only moves up (rule 2)


def test_user_owned_fields_are_never_touched(session: Session) -> None:
    created = ingest(session, env(caption="short"))
    session.commit()
    session.execute(
        text(
            "UPDATE items SET triage_status = 'kept', user_note = 'apply Monday',"
            " expires_on = '2027-02-01', expires_on_source = 'user' WHERE id = :id"
        ),
        {"id": created.item_id},
    )
    session.commit()
    ingest(session, env(capture_method="x_api", caption=RICH, idempotency_key="other-key"))
    session.commit()
    session.expire_all()
    item = session.get_one(Item, created.item_id)
    assert (item.triage_status, item.user_note, str(item.expires_on), item.expires_on_source) == (
        "kept",
        "apply Monday",
        "2027-02-01",
        "user",
    )


def test_changed_caption_sends_processed_item_back_for_analysis(session: Session) -> None:
    created = ingest(session, env(capture_method="share"))
    session.execute(
        text("UPDATE items SET processing_status = 'processed' WHERE id = :id"),
        {"id": created.item_id},
    )
    session.commit()
    session.expire_all()
    ingest(session, env(caption=RICH))
    session.commit()
    assert session.get_one(Item, created.item_id).processing_status == "discovered"


def test_merge_result_does_not_depend_on_capture_order(session: Session) -> None:
    envelopes = [
        env(capture_method="share", caption="Watch this"),
        env(capture_method="extension", caption=RICH, author_name="Creator One"),
        env(capture_method="export", caption=LURE, author_username="creator_one"),
    ]
    snapshots = set()
    for order in itertools.permutations(envelopes):
        session.execute(text("TRUNCATE captures, items RESTART IDENTITY CASCADE"))
        for e in order:
            ingest(session, e)
        session.commit()
        item = session.scalars(select(Item)).one()
        snapshots.add(
            (
                item.caption,
                item.author_username,
                item.author_name,
                item.content_availability,
                tuple(item.hashtags),
            )
        )
    assert len(snapshots) == 1


# ---------- HTTP API ----------


@pytest.fixture
def client(clean_db: None) -> TestClient:
    return TestClient(create_app(db_check=lambda: True))


@pytest.fixture
def token(session: Session) -> str:
    value = new_token()
    session.add(CaptureToken(client_name="shortcut", token_hash=hash_token(value)))
    session.commit()
    return value


def test_api_requires_a_valid_token(client: TestClient, token: str) -> None:
    body = {"capture_method": "share", "original_url": REEL}
    assert client.post("/api/captures", json=body).status_code == 401
    bad = {"Authorization": "Bearer cap_wrong"}
    assert client.post("/api/captures", json=body, headers=bad).status_code == 401


def test_api_accepts_a_capture(client: TestClient, token: str, session: Session) -> None:
    resp = client.post(
        "/api/captures",
        json={"capture_method": "share", "original_url": REEL + "?igsh=xyz"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 202
    assert resp.json()["outcome"] == "created"
    cap = session.scalars(select(Capture)).one()
    assert cap.idempotency_key == f"ig:share:{CODE}"
    assert cap.capture_token_id is not None
    tok = session.scalars(select(CaptureToken)).one()
    assert tok.last_used_at is not None


def test_api_rejects_revoked_tokens(client: TestClient, token: str, session: Session) -> None:
    session.execute(text("UPDATE capture_tokens SET revoked_at = now()"))
    session.commit()
    resp = client.post(
        "/api/captures",
        json={"capture_method": "share", "original_url": REEL},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 401


def test_api_rejects_bad_urls_and_unknown_fields(client: TestClient, token: str) -> None:
    headers = {"Authorization": f"Bearer {token}"}
    bad_url = {"capture_method": "share", "original_url": "ftp://example.com/x"}
    assert client.post("/api/captures", json=bad_url, headers=headers).status_code == 422
    extra = {"capture_method": "share", "original_url": REEL, "triage_status": "kept"}
    assert client.post("/api/captures", json=extra, headers=headers).status_code == 422


def test_api_rejects_bodies_over_2_mb(client: TestClient, token: str) -> None:
    resp = client.post(
        "/api/captures",
        json={
            "capture_method": "extension",
            "original_url": REEL,
            "raw_payload": {"html": "x" * (2 * 1024 * 1024)},
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 413
