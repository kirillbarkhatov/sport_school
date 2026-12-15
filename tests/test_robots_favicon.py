"""A5: /robots.txt и /favicon.ico отвечают 200, а не 404 в журнале."""

import pytest


@pytest.mark.django_db
def test_robots_allows_only_home(client):
    response = client.get("/robots.txt")
    assert response.status_code == 200 and response["Content-Type"].startswith("text/plain")
    assert response.content.decode() == "User-agent: *\nAllow: /$\nDisallow: /\n"
    assert "max-age=86400" in response["Cache-Control"]


@pytest.mark.django_db
def test_favicon_served(client):
    response = client.get("/favicon.ico")
    assert response.status_code == 200 and response["Content-Type"] == "image/x-icon"
    assert b"".join(response.streaming_content)[:4] == b"\x00\x00\x01\x00"  # заголовок ICO
