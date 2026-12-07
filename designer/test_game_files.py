"""Exercise multipart uploads and downloads through Django's real HTTP adapters."""

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse

from games import models, services
from games.exceptions import GameFileError

pytestmark = pytest.mark.django_db
FIXTURE = Path(__file__).resolve().parent.parent / "games/tests/fixtures/market-race.json"


def upload(content=None):
    """Each request needs a fresh upload because Django consumes its file stream."""
    return SimpleUploadedFile("market-race.json", FIXTURE.read_bytes() if content is None
                              else content, content_type="application/json")


@pytest.mark.parametrize("hx", [False, True])
def test_import_form_and_fixture(client, hx):
    headers = {"HTTP_HX_REQUEST": "true"} if hx else {}
    url = reverse("designer:game_import")
    page = client.get(url, **headers)
    assert page.status_code == 200
    assert (b"<html" in page.content) is not hx
    assert b'enctype="multipart/form-data"' in page.content
    assert b'hx-encoding="multipart/form-data"' in page.content
    assert b"Replace existing game" in page.content
    assert "HX-Request" in page.headers["Vary"]
    response = client.post(url, {"file": upload()}, **headers)
    game = models.GameDefinition.objects.get(slug="market-race")
    assert services.export_game(game) == json.loads(FIXTURE.read_bytes())
    target = reverse("designer:editor", args=[game.slug])
    assert response.status_code == (200 if hx else 302)
    assert response.headers["HX-Redirect" if hx else "Location"] == target


def test_export_delete_import_roundtrip(client):
    game = services.import_game(json.loads(FIXTURE.read_bytes()))
    session = services.start_session(game, ["Alice", "Bob"], seed=17)
    url = reverse("designer:game_export", args=[game.slug])
    response = client.get(url)
    assert response.status_code == 200
    assert response.headers["Content-Type"] == "application/json"
    assert response.headers["Content-Disposition"] == 'attachment; filename="market-race.json"'
    assert response.json() == json.loads(FIXTURE.read_bytes())
    assert "sessions" not in response.json()
    assert client.get(url, HTTP_HX_REQUEST="true").json() == response.json()
    assert client.post(reverse("designer:game_delete", args=[game.slug])).status_code == 302
    assert not models.GameSession.objects.filter(pk=session.pk).exists()
    assert client.post(reverse("designer:game_import"),
                       {"file": upload(response.content)}).status_code == 302
    assert client.get(url).json() == response.json()


@pytest.mark.parametrize("hx", [False, True])
@pytest.mark.parametrize("content", [b"{", b"\xff", b"[]", b"{}", b""])
def test_invalid_upload_creates_nothing(client, content, hx):
    response = client.post(reverse("designer:game_import"), {"file": upload(content)},
                           **({"HTTP_HX_REQUEST": "true"} if hx else {}))
    assert response.status_code == 200
    assert (b"<html" in response.content) is not hx
    assert response.context["problems"] or response.context["form"].errors
    assert b"<ul" in response.content
    assert not models.GameDefinition.objects.exists()
    assert not models.CardTemplate.objects.exists()


def test_conflict_replace_and_failed_replace(client):
    game = services.import_game(json.loads(FIXTURE.read_bytes()))
    session = services.start_session(game, ["Alice", "Bob"], seed=5)
    url = reverse("designer:game_import")
    response = client.post(url, {"file": upload()})
    assert response.context["problems"]
    assert models.GameDefinition.objects.get().pk == game.pk
    invalid = json.loads(FIXTURE.read_bytes())
    invalid["min_players"] = -1
    invalid["max_players"] = -2
    response = client.post(url, {"file": upload(json.dumps(invalid).encode()), "replace": "on"})
    assert len(response.context["problems"]) >= 2
    assert models.GameSession.objects.filter(pk=session.pk).exists()
    response = client.post(url, {"file": upload(), "replace": "on"})
    assert response.status_code == 302
    assert models.GameDefinition.objects.count() == 1
    assert not models.GameSession.objects.filter(pk=session.pk).exists()


@pytest.mark.parametrize("hx", [False, True])
def test_problem_lists_are_complete_and_escaped(client, hx):
    headers = {"HTTP_HX_REQUEST": "true"} if hx else {}
    problems = ["<script>alert(1)</script>", "Another problem"]
    with patch("designer.views.services.import_game", side_effect=GameFileError(problems)):
        response = client.post(reverse("designer:game_import"), {"file": upload()}, **headers)
    assert b"<li>&lt;script&gt;alert(1)&lt;/script&gt;</li>" in response.content
    assert b"<li>Another problem</li>" in response.content
    game = services.import_game(json.loads(FIXTURE.read_bytes()))
    with patch("designer.views.services.export_game", side_effect=GameFileError(problems)):
        response = client.get(reverse("designer:game_export", args=[game.slug]), **headers)
    assert response.status_code == 200
    assert (b"<html" in response.content) is not hx
    assert b"<li>&lt;script&gt;alert(1)&lt;/script&gt;</li>" in response.content
    assert b"<li>Another problem</li>" in response.content
    assert "Content-Disposition" not in response.headers


def test_navigation_methods_missing_file_and_csrf(client):
    game = services.import_game(json.loads(FIXTURE.read_bytes()))
    export_url = reverse("designer:game_export", args=[game.slug])
    import_url = reverse("designer:game_import")
    for url in [reverse("designer:home"), reverse("designer:editor", args=[game.slug])]:
        assert f'href="{export_url}"'.encode() in client.get(url).content
    assert f'href="{import_url}"'.encode() in client.get("/").content
    assert client.post(export_url).status_code == 405
    assert client.put(import_url).status_code == 405
    assert client.get("/games/missing/export/").status_code == 404
    assert "file" in client.post(import_url).context["form"].errors
    secure_client = Client(enforce_csrf_checks=True)
    assert secure_client.post(import_url, {"file": upload()}).status_code == 403
    secure_client.get(import_url)
    response = secure_client.post(import_url, {"file": upload(), "replace": "on",
                                 "csrfmiddlewaretoken": secure_client.cookies["csrftoken"].value})
    assert response.status_code == 302


@pytest.mark.parametrize("hx", [False, True])
def test_import_slug_reserved_on_create_and_edit(client, hx):
    headers = {"HTTP_HX_REQUEST": "true"} if hx else {}
    data = {"name": "Reserved", "slug": "import", "min_players": 2, "max_players": 4}
    response = client.post(reverse("designer:game_create"), data, **headers)
    assert response.context["form"].errors.as_data()["slug"][0].code == "reserved"
    assert not models.GameDefinition.objects.exists()
    game = services.import_game(json.loads(FIXTURE.read_bytes()))
    response = client.post(reverse("designer:editor", args=[game.slug]), data, **headers)
    assert response.context["form"].errors.as_data()["slug"][0].code == "reserved"
    game.refresh_from_db()
    assert game.slug == "market-race"
