from pathlib import Path

from fastapi.testclient import TestClient

from content_analyzer.main import create_app


def test_serves_the_built_inbox_page(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<!doctype html><title>Saves inbox</title>")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("console.log('hi')")
    client = TestClient(create_app(db_check=lambda: True, web_dir=tmp_path))

    page = client.get("/")
    assert page.status_code == 200
    assert "Saves inbox" in page.text
    assert client.get("/assets/app.js").status_code == 200
    # API routes still win over the static mount.
    assert client.get("/healthz").json() == {"status": "ok"}


def test_no_page_without_a_build(tmp_path: Path) -> None:
    client = TestClient(create_app(db_check=lambda: True, web_dir=tmp_path))
    assert client.get("/").status_code == 404
    assert client.get("/healthz").status_code == 200
