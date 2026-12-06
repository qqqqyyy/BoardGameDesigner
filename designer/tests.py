"""Exercise real forms, service writes and both Django/HTMX response contracts."""

import json
import re

import pytest
from django.contrib.staticfiles import finders
from django.urls import reverse

from designer.forms import CardForm, PieceForm
from designer.views import TABS
from games import models, services

pytestmark = pytest.mark.django_db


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
    """The list is read-only; mutations use explicit POST endpoints."""
    assert client.post(reverse("designer:home")).status_code == 405


@pytest.fixture
def game():
    return services.save_design(models.GameDefinition(name="Tiny game", slug="tiny"))


def item_url(game, kind, pk=None, parent=None):
    name = "designer:item" if pk else "designer:items"
    url = reverse(name, args=[game.slug, kind, pk] if pk else [game.slug, kind])
    return f"{url}?parent={parent.pk}" if parent else url


@pytest.mark.parametrize("hx", [False, True])
@pytest.mark.parametrize("tab", [key for key, label in TABS])
def test_editor_tabs(client, game, tab, hx):
    response = client.get(reverse("designer:editor", args=[game.slug]), {"tab": tab},
                          **({"HTTP_HX_REQUEST": "true"} if hx else {}))
    assert response.status_code == 200
    html = response.content.decode()
    assert 'id="editor"' in html
    assert ("<html" in html) is not hx
    assert "HX-Request" in response.headers["Vary"]


def test_create_game_and_list(client):
    response = client.post(reverse("designer:game_create"), {
        "name": "New design", "slug": "new-design", "min_players": 1, "max_players": 3})
    assert response.status_code == 302
    assert response.url == "/games/new-design/"
    assert b"New design" in client.get("/").content


@pytest.mark.parametrize("hx", [False, True])
def test_create_game_rejects_reserved_slug(client, hx):
    """Both response modes show a field error instead of saving an unreachable game."""
    response = client.post(reverse("designer:game_create"), {
        "name": "New design", "slug": "new", "min_players": 1, "max_players": 3,
    }, **({"HTTP_HX_REQUEST": "true"} if hx else {}))
    assert response.status_code == 200
    assert response.context["form"].errors.as_data()["slug"][0].code == "reserved"
    assert b"This slug is reserved" in response.content
    assert (b"<html" in response.content) is not hx
    assert "Location" not in response.headers
    assert "HX-Redirect" not in response.headers
    assert not models.GameDefinition.objects.exists()


def test_card_attributes_post_and_inline_edit(client, game):
    for key, kind, default in [("power", "int", 0), ("flying", "bool", False),
                                ("class", "choice", "mage")]:
        services.save_design(models.AttributeDefinition(
            game=game, applies_to="card", key=key, label=key.title(), type=kind,
            default=default, choices=["mage", "warrior"] if kind == "choice" else []))
    response = client.post(item_url(game, "cards"), {
        "name": "Wizard", "text": "A spell", "effects": "[]", "attr_power": "4",
        "attr_flying": "false", "attr_class": "mage"}, HTTP_HX_REQUEST="true")
    assert response.status_code == 200
    card = game.cards.get()
    assert card.attributes == {"power": 4, "flying": False, "class": "mage"}
    assert b"<html" not in response.content
    url = item_url(game, "cards", card.pk)
    edit = client.get(url, HTTP_HX_REQUEST="true")
    assert b'name="attr_power"' in edit.content
    assert b'<option value="false" selected>' in edit.content
    saved = client.post(url, {"name": "Wizard II", "effects": "[]", "attr_power": "5",
                              "attr_flying": "true", "attr_class": "warrior"},
                        HTTP_HX_REQUEST="true")
    assert b"Wizard II" in saved.content
    assert b'name="attr_power"' not in saved.content
    card.refresh_from_db()
    assert card.attributes["flying"] is True


@pytest.mark.parametrize("form_class,model,scope,extra", [
    (CardForm, models.CardTemplate, "card", {"effects": "[]"}),
    (PieceForm, models.PieceTemplate, "piece", {"owner_kind": "player", "count_per_player": 1}),
])
def test_dynamic_required_invalid_and_defaults(game, form_class, model, scope, extra):
    services.save_design(models.AttributeDefinition(
        game=game, applies_to=scope, key="power", label="Power", type="int", required=True))
    for value in ("", "wrong"):
        form = form_class({"name": "Unit", "attr_power": value, **extra},
                          instance=model(game=game), game=game)
        assert not form.is_valid()
    form = form_class({"name": "Unit", "attr_power": "0", **extra},
                      instance=model(game=game), game=game)
    assert form.is_valid(), form.errors
    assert form.cleaned_data["attributes"]["power"] == 0


def test_nested_editors_grid_and_links(client, game):
    board = services.save_design(models.BoardDefinition(game=game, name="Map", width=2, height=2))
    url = reverse("designer:toggle_space", args=[game.slug, board.pk])
    response = client.post(url, {"x": 1, "y": 0}, HTTP_HX_REQUEST="true")
    assert response.status_code == 200
    assert board.spaces.get().key == "cell-1-0"
    assert b'aria-pressed="true"' in response.content
    response = client.get(reverse("designer:editor", args=[game.slug]), {"tab": "boards"})
    assert b"Space" in response.content
    assert client.post(url, {"x": 2, "y": 0}).status_code == 400
    client.post(url, {"x": 1, "y": 0}, HTTP_HX_REQUEST="true")
    assert not board.spaces.exists()
    response = client.post(item_url(game, "spaces", parent=board), {
        "key": "start", "label": "Start", "x": 0, "y": 0}, HTTP_HX_REQUEST="true")
    assert response.status_code == 200
    assert response.headers["HX-Retarget"] == "#editor"
    space = board.spaces.get()
    response = client.post(item_url(game, "links", parent=board), {"a": space.pk, "b": space.pk})
    assert response.status_code == 302
    assert board.links.count() == 1


def test_deck_entry_and_cross_game_guards(client, game):
    other = services.save_design(models.GameDefinition(name="Other", slug="other"))
    foreign = services.save_design(models.CardTemplate(game=other, name="Foreign"))
    deck = services.save_design(models.DeckDefinition(game=game, name="Main", key="main"))
    url = item_url(game, "entries", parent=deck)
    response = client.post(url, {"card": foreign.pk, "count": 2}, HTTP_HX_REQUEST="true")
    assert response.status_code == 200
    assert b"Select a valid choice" in response.content
    assert not deck.entries.exists()
    card = services.save_design(models.CardTemplate(game=game, name="Local"))
    assert client.post(url, {"card": card.pk, "count": 2}).status_code == 302
    assert deck.entries.get().count == 2
    assert client.get(item_url(other, "entries", parent=deck)).status_code == 404
    assert client.post(item_url(other, "cards", card.pk), {"operation": "delete"}).status_code == 404
    assert client.get(item_url(game, "cards", card.pk)).status_code == 200
    assert client.get(item_url(game, "cards", card.pk) + "?operation=delete").status_code == 200
    assert game.cards.count() == 1


def test_phase_actions_order_and_validation(client, game):
    action = services.save_design(models.ActionDefinition(
        game=game, key="pass", label="Pass", kind="pass"))
    response = client.post(item_url(game, "phases"), {
        "name": "Main", "order": 0, "allowed_actions": [action.pk], "end_condition": "on_pass"},
        HTTP_HX_REQUEST="true")
    assert response.status_code == 200
    phase = game.phases.get()
    assert list(phase.allowed_actions.all()) == [action]
    edit = client.get(item_url(game, "phases", phase.pk), HTTP_HX_REQUEST="true")
    assert b'type="checkbox"' in edit.content
    second = services.save_design(models.PhaseDefinition(game=game, name="End", order=0))
    client.post(item_url(game, "phases", second.pk), {"operation": "up"}, HTTP_HX_REQUEST="true")
    assert list(game.phases.values_list("pk", flat=True)) == [second.pk, phase.pk]
    url = reverse("designer:validate", args=[game.slug])
    assert b"has no actions" in client.get(url, HTTP_HX_REQUEST="true").content
    assert b"<html" in client.get(url).content
    client.post(item_url(game, "phases", second.pk), {"operation": "delete"})
    assert b"No problems found" in client.get(url).content


def test_csrf_is_required(game):
    from django.test import Client

    response = Client(enforce_csrf_checks=True).post(item_url(game, "cards"), {"name": "No token"})
    assert response.status_code == 403


def test_service_validation_errors_remain_visible(client, game):
    data = {"key": "main", "name": "Main", "scope": "shared", "role": "draw"}
    client.post(item_url(game, "decks"), data)
    response = client.post(item_url(game, "decks"), data, HTTP_HX_REQUEST="true")
    assert response.status_code == 200
    assert b"already exists" in response.content
    assert game.decks.count() == 1


def test_build_small_design_through_http(client, game):
    """All design components can be authored using the same POSTs as the UI."""
    def add(kind, data, parent=None):
        response = client.post(item_url(game, kind, parent=parent), data,
                               HTTP_HX_REQUEST="true")
        assert response.status_code == 200
        assert b'class="errorlist"' not in response.content
        return response

    add("attributes", {"applies_to": "card", "key": "cost", "label": "Cost", "type": "int",
                       "default": "0", "choices": "[]", "required": "on"})
    add("cards", {"name": "Coin", "attr_cost": "1", "effects":
                  '[{"type": "gain", "counter": "vp", "amount": 1}]'})
    add("decks", {"name": "Main", "key": "main", "scope": "shared", "role": "draw"})
    deck = game.decks.get()
    add("entries", {"card": game.cards.get().pk, "count": 12}, parent=deck)
    add("boards", {"name": "Track", "layout": "grid", "width": 3, "height": 1})
    add("pieces", {"name": "Pawn", "owner_kind": "player", "count_per_player": 1})
    add("actions", {"key": "pass", "label": "Pass", "kind": "pass", "params": "{}",
                    "effects": "[]"})
    add("phases", {"name": "Main", "order": 0, "end_condition": "on_pass",
                   "allowed_actions": [game.actions.get().pk]})
    response = client.post(reverse("designer:editor", args=[game.slug]) + "?tab=setup", {
        "setup": '{"hand_size": 2, "draw_deck": "main", "counters": {"vp": 0}}',
        "win_conditions": '[{"type": "counter_at_least", "counter": "vp", "value": 5}]'},
        HTTP_HX_REQUEST="true")
    assert b"Saved." in response.content
    assert b"No problems found" in client.get(
        reverse("designer:validate", args=[game.slug]), HTTP_HX_REQUEST="true").content


def test_required_space_attributes_have_recovery_form(client, game):
    services.save_design(models.AttributeDefinition(
        game=game, applies_to="space", key="terrain", label="Terrain", type="text", required=True))
    board = services.save_design(models.BoardDefinition(game=game, name="Map"))
    response = client.post(reverse("designer:toggle_space", args=[game.slug, board.pk]),
                           {"x": 0, "y": 0}, HTTP_HX_REQUEST="true")
    assert response.status_code == 200
    assert b"Add a space with the form" in response.content
    assert b'name="attr_terrain"' in response.content
    assert not board.spaces.exists()


def test_invalid_parent_and_foreign_phase_action(client, game):
    assert client.get(item_url(game, "entries") + "?parent=bad").status_code == 404
    other = services.save_design(models.GameDefinition(name="Other", slug="other"))
    action = services.save_design(models.ActionDefinition(
        game=other, key="pass", label="Pass", kind="pass"))
    response = client.post(item_url(game, "phases"), {
        "name": "Main", "order": 0, "end_condition": "on_pass", "allowed_actions": [action.pk]},
        HTTP_HX_REQUEST="true")
    assert b"Select a valid choice" in response.content
    assert not game.phases.exists()


@pytest.mark.parametrize("hx", [False, True])
@pytest.mark.parametrize("bad_slug", ["other", "invalid slug", "", "new"])
def test_failed_overview_preserves_routing_and_can_be_corrected(client, game, hx, bad_slug):
    """A bound ModelForm must not route the next submission to another game."""
    other = services.save_design(models.GameDefinition(name="Other", slug="other"))
    url = reverse("designer:editor", args=[game.slug])
    headers = {"HTTP_HX_REQUEST": "true"} if hx else {}
    data = {"name": "Edited", "slug": bad_slug, "min_players": 1, "max_players": 3}
    response = client.post(url, data, **headers)
    assert response.status_code == 200
    assert response.context["form"].errors["slug"]
    if bad_slug == "new":
        assert response.context["form"].errors.as_data()["slug"][0].code == "reserved"
        assert b"This slug is reserved" in response.content
    assert (b"<html" in response.content) is not hx
    assert "Location" not in response.headers
    assert "HX-Redirect" not in response.headers
    assert response.context["form"]["slug"].value() == bad_slug
    assert response.context["game"].slug == "tiny"
    html = response.content.decode()
    action = re.search(r'<form[^>]+action="([^"]+)"', html).group(1)
    assert action == f"{url}?tab=overview"
    assert f'hx-post="{action}"' in html
    for key, _label in TABS:
        assert f'href="{url}?tab={key}"' in html
    assert 'href="/games/tiny/validate/"' in html
    game.refresh_from_db()
    assert game.name == "Tiny game"
    assert game.slug == "tiny"

    data["slug"] = "corrected"
    saved = client.post(action, data, **headers)
    assert saved.status_code == (200 if hx else 302)
    game.refresh_from_db()
    other.refresh_from_db()
    assert (game.name, game.slug) == ("Edited", "corrected")
    assert (other.name, other.slug) == ("Other", "other")


@pytest.mark.parametrize("hx", [False, True])
def test_successful_slug_change_redirect_contract(client, game, hx):
    """HTMX must see HX-Redirect on a 200; normal browsers need Location on a 302."""
    response = client.post(reverse("designer:editor", args=[game.slug]), {
        "name": game.name, "slug": "renamed", "min_players": 1, "max_players": 3,
    }, **({"HTTP_HX_REQUEST": "true"} if hx else {}))
    if hx:
        assert response.status_code == 200
        assert response.headers["HX-Redirect"] == "/games/renamed/"
        assert "Location" not in response.headers
        assert "HX-Request" in response.headers["Vary"]
    else:
        assert response.status_code == 302
        assert response.url == "/games/renamed/?tab=overview"
        assert "HX-Redirect" not in response.headers
    game.refresh_from_db()
    assert game.slug == "renamed"
    assert client.get("/games/renamed/").status_code == 200


@pytest.mark.parametrize("hx", [False, True])
@pytest.mark.parametrize("scope,kind", [("card", "cards"), ("piece", "pieces"), ("space", "spaces")])
def test_changed_boolean_schema_can_be_repaired(client, game, hx, scope, kind):
    """Schema changes leave old JSON intact; opening a ModelForm must allow repair."""
    definition = services.save_design(models.AttributeDefinition(
        game=game, applies_to=scope, key="flag", label="Flag", type="text", required=True))
    parent = None
    if scope == "card":
        obj = models.CardTemplate(game=game, name="Unit")
        data = {"name": "Unit", "effects": "[]"}
    elif scope == "piece":
        obj = models.PieceTemplate(game=game, name="Unit")
        data = {"name": "Unit", "owner_kind": "player", "count_per_player": 1}
    else:
        parent = services.save_design(models.BoardDefinition(game=game, name="Board"))
        obj = models.Space(board=parent, key="start", x=0, y=0)
        data = {"key": "start", "x": 0, "y": 0}
    obj.attributes = {"flag": "old text"}
    services.save_design(obj)
    definition.type = "bool"
    services.save_design(definition)
    url = item_url(game, kind, obj.pk, parent)
    headers = {"HTTP_HX_REQUEST": "true"} if hx else {}
    opened = client.get(url, **headers)
    assert opened.status_code == 200
    assert opened.context["form"]["attr_flag"].value() == ""
    assert b"Stored value is incompatible" in opened.content
    obj.refresh_from_db()
    assert obj.attributes == {"flag": "old text"}
    invalid = client.post(url, {**data, "attr_flag": ""}, **headers)
    assert invalid.status_code == 200
    assert invalid.context["form"].errors
    saved = client.post(url, {**data, "attr_flag": "false"}, **headers)
    assert saved.status_code == (200 if hx else 302)
    obj.refresh_from_db()
    assert obj.attributes == {"flag": False}
