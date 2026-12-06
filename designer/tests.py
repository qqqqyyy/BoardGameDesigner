"""Frontend test scaffold for Django test-client checks."""

import json
import re

from django.contrib.staticfiles import finders
from django.urls import reverse


def test_home_renders_layout_and_local_assets(client):
    """A normal request must include the shared layout and usable static URLs."""
    response = client.get(reverse("designer:home"))

    assert response.status_code == 200
    html = response.content.decode()
    assert "No games yet" in html
    assert '<nav ' in html
    assert '<script src="/static/vendor/htmx.min.js" defer></script>' in html
    assert '/static/css/app.css' in html
    assert finders.find("vendor/htmx.min.js")
    assert finders.find("css/app.css")
    headers = json.loads(re.search(r"hx-headers='([^']+)'", html).group(1))
    assert len(headers["X-CSRFToken"]) == 64
    assert "csrftoken" in response.cookies
    assert "HX-Request" in response.headers["Vary"]


def test_home_htmx_returns_only_content(client):
    """HTMX swaps a fragment into the current page, so omit the document shell."""
    response = client.get(reverse("designer:home"), HTTP_HX_REQUEST="true")

    assert response.status_code == 200
    html = response.content.decode()
    assert "No games yet" in html
    assert 'id="game-list"' in html
    assert "<html" not in html
    assert "<nav" not in html
    assert "<script" not in html
    assert "HX-Request" in response.headers["Vary"]


def test_home_does_not_accept_post(client):
    """The scaffold is read-only; state-changing requests need future service views."""
    assert client.post(reverse("designer:home")).status_code == 405
