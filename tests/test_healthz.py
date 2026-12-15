import os

import pytest
from fastapi.testclient import TestClient

from content_analyzer.main import create_app


def test_healthz_ok_when_database_up() -> None:
    client = TestClient(create_app(db_check=lambda: True))
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_healthz_fail_when_database_down() -> None:
    client = TestClient(create_app(db_check=lambda: False))
    resp = client.get("/healthz")
    assert resp.status_code == 503
    assert resp.json() == {"status": "fail"}


def test_healthz_reveals_nothing_else() -> None:
    client = TestClient(create_app(db_check=lambda: True))
    assert set(client.get("/healthz").json()) == {"status"}


@pytest.mark.db
@pytest.mark.skipif("DATABASE_URL" not in os.environ, reason="needs Postgres")
def test_healthz_against_real_database() -> None:
    client = TestClient(create_app())
    assert client.get("/healthz").status_code == 200
