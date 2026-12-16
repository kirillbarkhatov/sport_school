"""BL-37: оболочка Mini App «Кабинет» /cabinet/… — cabinet.html из той же сборки, что и трансляция."""

import pytest
from django.test import override_settings

from results import spa


@pytest.fixture
def built(tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><p>live</p>", encoding="utf-8")
    (tmp_path / "cabinet.html").write_text('<!doctype html><div id="cabinet"></div>', encoding="utf-8")
    spa._cache.clear()
    with override_settings(LIVE_FRONTEND_DIR=tmp_path):
        yield tmp_path
    spa._cache.clear()


@pytest.mark.django_db
@pytest.mark.parametrize("path", ["/cabinet/", "/cabinet/athletes/7", "/cabinet/profile"])
def test_any_path_inside_cabinet_serves_cabinet_html(client, built, path):
    response = client.get(path)
    assert response.status_code == 200
    assert b'<div id="cabinet">' in response.content
    assert "no-cache" in response["Cache-Control"]
    assert response["Referrer-Policy"] == "no-referrer"


@pytest.mark.django_db
def test_live_still_serves_index(client, built):
    assert b"live" in client.get("/live/x").content


@pytest.mark.django_db
def test_not_built_gives_503(client, tmp_path):
    spa._cache.clear()
    with override_settings(LIVE_FRONTEND_DIR=tmp_path):
        assert client.get("/cabinet/").status_code == 503


@pytest.mark.django_db
def test_only_get(client, built):
    assert client.post("/cabinet/").status_code == 405
