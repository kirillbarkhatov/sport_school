"""B2: оболочка фронтенда трансляции /live/… (ADR-0001)."""

import pytest
from django.test import override_settings

from results import spa


@pytest.fixture
def built(tmp_path):
    (tmp_path / "index.html").write_text('<!doctype html><div id="root"></div>', encoding="utf-8")
    spa._cache.clear()
    with override_settings(LIVE_FRONTEND_DIR=tmp_path):
        yield tmp_path
    spa._cache.clear()


@pytest.mark.django_db
@pytest.mark.parametrize("path", ["/live/", "/live/abc123", "/live/abc123/table/2"])
def test_any_path_inside_live_serves_index_without_cache(client, built, path):
    response = client.get(path)
    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/html")
    assert b'<div id="root">' in response.content
    assert "no-cache" in response["Cache-Control"]


@pytest.mark.django_db
def test_new_build_is_served_immediately(client, built):
    client.get("/live/")
    index = built / "index.html"
    index.write_text("<!doctype html><p>v2</p>", encoding="utf-8")
    import os

    st = index.stat()
    os.utime(index, (st.st_atime, st.st_mtime + 10))
    assert b"v2" in client.get("/live/x").content


@pytest.mark.django_db
def test_not_built_gives_503(client, tmp_path):
    spa._cache.clear()
    with override_settings(LIVE_FRONTEND_DIR=tmp_path / "missing"):
        assert client.get("/live/x").status_code == 503


@pytest.mark.django_db
def test_only_get(client, built):
    assert client.post("/live/x").status_code == 405


@pytest.mark.django_db
def test_telegram_app_url_injected_for_open_in_telegram(client, built):
    (built / "index.html").write_text("<!doctype html><html><head><title>x</title></head><body></body></html>")
    spa._cache.clear()
    with override_settings(BOT_NAME="@test_bot", LIVE_TELEGRAM_APP="live"):
        content = client.get("/live/tok").content
    assert b'<meta name="tg-app-url" content="https://t.me/test_bot/live" /></head>' in content
    with override_settings(BOT_NAME=None):
        assert b"tg-app-url" not in client.get("/live/tok").content
