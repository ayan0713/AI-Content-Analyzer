"""Inbox read/triage API against a real Postgres. All data invented."""

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from content_analyzer.captures import ingest
from content_analyzer.contracts import CaptureEnvelope
from content_analyzer.main import create_app
from tests.conftest import needs_db
from tests.test_urls import fake_shortcode

pytestmark = [pytest.mark.db, needs_db]


def add(session: Session, n: int, caption: str, **analysis: Any) -> int:
    code = fake_shortcode(datetime(2026, 2, 1, tzinfo=UTC) + timedelta(days=n))
    r = ingest(
        session,
        CaptureEnvelope(
            capture_method="export",
            original_url=f"https://www.instagram.com/reel/{code}/",
            caption=caption,
            captured_at=datetime(2026, 6, 1, tzinfo=UTC) + timedelta(days=n),
        ),
    )
    session.commit()
    if analysis:
        sets = ", ".join(f"{k} = :{k}" for k in analysis)
        session.execute(
            text(f"UPDATE items SET {sets} WHERE id = :id"),  # noqa: S608 - test-only keys
            {**analysis, "id": r.item_id},
        )
        session.commit()
    return r.item_id


@pytest.fixture
def client(clean_db: None) -> TestClient:
    return TestClient(create_app(db_check=lambda: True))


def ids(resp: Any) -> list[int]:
    return [i["id"] for i in resp.json()["items"]]


def test_inbox_ranking(client: TestClient, session: Session) -> None:
    today = date.today()
    low = add(session, 0, "general tips", relevance=1)
    high = add(session, 1, "fde program", relevance=3)
    high_soon = add(
        session,
        2,
        "fde deadline soon",
        relevance=3,
        expires_on=today + timedelta(days=3),
        expires_on_source="machine",
    )
    expired = add(
        session,
        3,
        "old program",
        relevance=3,
        expires_on=today - timedelta(days=1),
        expires_on_source="machine",
    )
    unanalysed = add(session, 4, "not analysed yet")

    resp = client.get("/api/items")
    assert resp.status_code == 200
    assert resp.json()["total"] == 5
    assert ids(resp) == [high_soon, high, unanalysed, low, expired]


def test_triage_moves_items_between_views(client: TestClient, session: Session) -> None:
    a = add(session, 0, "keep me")
    b = add(session, 1, "dismiss me")
    assert client.patch(f"/api/items/{a}", json={"triage_status": "kept"}).status_code == 200
    assert client.patch(f"/api/items/{b}", json={"triage_status": "dismissed"}).status_code == 200
    assert ids(client.get("/api/items")) == []
    assert ids(client.get("/api/items", params={"view": "kept"})) == [a]
    assert ids(client.get("/api/items", params={"view": "dismissed"})) == [b]


def test_snooze_hides_until_time_is_up(client: TestClient, session: Session) -> None:
    a = add(session, 0, "later")
    future = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    assert client.patch(f"/api/items/{a}", json={"triage_status": "snoozed"}).status_code == 422
    r = client.patch(f"/api/items/{a}", json={"triage_status": "snoozed", "snoozed_until": future})
    assert r.status_code == 200
    assert ids(client.get("/api/items")) == []
    assert ids(client.get("/api/items", params={"view": "snoozed"})) == [a]

    session.execute(text("UPDATE items SET snoozed_until = now() - interval '1 minute'"))
    session.commit()
    assert ids(client.get("/api/items")) == [a]


def test_owner_deadline_and_note(client: TestClient, session: Session) -> None:
    a = add(session, 0, "program")
    body = client.patch(
        f"/api/items/{a}", json={"expires_on": "2027-02-01", "user_note": "  ask Sam  "}
    ).json()
    assert (body["expires_on"], body["expires_on_source"], body["user_note"]) == (
        "2027-02-01",
        "user",
        "ask Sam",
    )
    cleared = client.patch(f"/api/items/{a}", json={"expires_on": None}).json()
    assert (cleared["expires_on"], cleared["expires_on_source"]) == (None, None)


def test_patch_rejects_machine_fields(client: TestClient, session: Session) -> None:
    a = add(session, 0, "x")
    assert client.patch(f"/api/items/{a}", json={"relevance": 3}).status_code == 422
    assert client.patch("/api/items/999999", json={"triage_status": "kept"}).status_code == 404


def test_search_and_filters(client: TestClient, session: Session) -> None:
    a = add(session, 0, "Forward deployed engineer internships", relevance=3)
    add(session, 1, "pasta recipe", relevance=0)
    session.execute(text("UPDATE items SET suggested_action = 'apply' WHERE id = :id"), {"id": a})
    session.commit()
    assert ids(client.get("/api/items", params={"q": "internship"})) == [a]
    assert ids(client.get("/api/items", params={"action": "apply"})) == [a]
    assert ids(client.get("/api/items", params={"min_relevance": 2})) == [a]
    assert client.get("/api/items", params={"action": "nope"}).status_code == 422


def test_stats(client: TestClient, session: Session) -> None:
    add(session, 0, 'Comment "AI" and I\'ll send it')
    add(session, 1, "short")
    body = client.get("/api/stats").json()
    assert body["triage"] == {"inbox": 2}
    assert body["availability"] == {"lure": 1, "thin": 1}
    assert float(body["llm_spent_today_usd"]) == 0.0
