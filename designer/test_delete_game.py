"""Test the confirmation boundary and real cascades through Django's HTTP client."""
from unittest.mock import patch

import pytest
from django.apps import apps
from django.test import Client
from django.urls import reverse

from games import models, services

pytestmark = pytest.mark.django_db


def snapshot():
    """Compare stored rows, including M2M joins, to detect unintended GET writes."""
    return {model._meta.label: list(model.objects.order_by("pk").values())
            for model in apps.get_app_config("games").get_models(include_auto_created=True)}


def make_game(slug):
    """Use domain services to create a small playable design with session history."""
    game = services.save_design(models.GameDefinition(
        name=slug, slug=slug,
        win_conditions=[{"type": "counter_at_least", "counter": "vp", "value": 1}],
    ))
    services.save_design(models.CardTemplate(game=game, name="Card"))
    action = services.save_design(models.ActionDefinition(
        game=game, key="win", label="Win", kind="custom",
        effects=[{"type": "gain", "counter": "vp", "amount": 1}],
    ))
    services.save_design(models.PhaseDefinition(game=game, name="Main"),
                         allowed_actions=[action])
    session = services.start_session(game, ["Alice", "Bob"], seed=1)
    services.submit_action(session.pk, {"key": "win", "seat_index": 0, "params": {}}, 0)
    services.start_session(game, ["Carol", "Dan"], seed=2)
    return game


@pytest.fixture
def game():
    return make_game("delete-me")


@pytest.mark.parametrize("hx", [False, True])
def test_get_counts_without_mutation(client, game, hx):
    before = snapshot()
    with patch("designer.views.services.delete_game") as delete:
        response = client.get(reverse("designer:game_delete", args=[game.slug]),
                              **({"HTTP_HX_REQUEST": "true"} if hx else {}))
    delete.assert_not_called()
    assert response.status_code == 200
    assert snapshot() == before
    assert response.context["counts"] == {
        "games": 1, "attributes": 0, "cards": 1, "decks": 0, "deck_entries": 0,
        "boards": 0, "spaces": 0, "space_links": 0, "pieces": 0, "actions": 1,
        "phases": 1, "allowed_actions": 1, "sessions": 2, "seats": 4, "events": 1,
    }
    body = response.content.decode()
    for label, count in response.context["deletion_rows"]:
        assert f"<dt>{label}</dt><dd>{count}</dd>" in body
    assert '<button class="danger" type="submit">Delete permanently</button>' in body
    assert 'name="csrfmiddlewaretoken"' in body
    assert f'href="/games/{game.slug}/">Cancel</a>' in body
    assert ("<!doctype html>" in body) == (not hx)
    assert "HX-Request" in response.headers["Vary"]


@pytest.mark.parametrize("hx", [False, True])
def test_post_deletes_only_selected_game_and_redirects_with_message(client, hx):
    make_game("keep-me")
    kept = snapshot()
    game = make_game("delete-me")
    response = client.post(reverse("designer:game_delete", args=[game.slug]),
                           **({"HTTP_HX_REQUEST": "true"} if hx else {}))
    assert response.status_code == (200 if hx else 302)
    assert response.headers["HX-Redirect" if hx else "Location"] == "/"
    assert snapshot() == kept
    home = client.get("/")
    assert 'role="status"' in home.content.decode()
    assert "and its play-test sessions were deleted." in home.content.decode()
    assert [message.tags for message in home.context["messages"]] == ["success"]
    assert "were deleted" not in client.get("/").content.decode()


@pytest.mark.parametrize("method", ["get", "post"])
@pytest.mark.parametrize("hx", [False, True])
def test_missing_game_is_404(client, method, hx):
    assert getattr(client, method)("/games/missing/delete/",
                                   **({"HTTP_HX_REQUEST": "true"} if hx else {})).status_code == 404


def test_navigation_links(client, game):
    url = reverse("designer:game_delete", args=[game.slug])
    for page in ("/", reverse("designer:editor", args=[game.slug])):
        assert f'href="{url}"' in client.get(page).content.decode()


def test_csrf_and_unsupported_methods_do_not_delete(client, game):
    url = reverse("designer:game_delete", args=[game.slug])
    before = snapshot()
    for method in ("put", "patch", "delete", "head"):
        assert getattr(client, method)(url).status_code == 405
    protected = Client(enforce_csrf_checks=True)
    assert protected.post(url).status_code == 403
    protected.get(url)
    assert snapshot() == before
    response = protected.post(url, {"csrfmiddlewaretoken": protected.cookies["csrftoken"].value})
    assert response.status_code == 302
    assert not models.GameDefinition.objects.filter(pk=game.pk).exists()


def test_game_name_is_escaped(client, game):
    game.name = "<script>alert(1)</script>"
    services.save_design(game)
    url = reverse("designer:game_delete", args=[game.slug])
    for response in (client.get(url), client.post(url, follow=True)):
        body = response.content.decode()
        assert game.name not in body
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in body
