"""Exercise the rendered play controls against real seeded engine services."""
import html
import json
import re

import pytest
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from games import models, services

pytestmark = pytest.mark.django_db


@pytest.fixture
def market():
    call_command("seed_example")
    return models.GameDefinition.objects.get(slug="market-race")


def start(client, market, hx=False):
    response = client.post(reverse("designer:playtest", args=[market.slug]),
                           {"seat_names": "Alice\nBob", "seed": "42"},
                           **({"HTTP_HX_REQUEST": "true"} if hx else {}))
    session = models.GameSession.objects.get()
    url = reverse("designer:session", args=[session.pk])
    assert response.status_code == (200 if hx else 302)
    assert response.headers["HX-Redirect" if hx else "Location"] == url
    return session


def controls(response):
    """Read exactly the escaped JSON and version a browser submits from HTML."""
    body = response.content.decode()
    return [(json.loads(html.unescape(action)), int(version)) for action, version in re.findall(
        r'name="action" value="([^"]+)">\s*<input type="hidden" name="expected_version" '
        r'value="(\d+)">', body)]


@pytest.mark.parametrize("hx", [False, True])
def test_start_and_render(client, market, hx):
    session = start(client, market, hx)
    assert session.seed == 42
    assert list(session.seats.values_list("name", flat=True)) == ["Alice", "Bob"]
    response = client.get(reverse("designer:session", args=[session.pk]),
                          **({"HTTP_HX_REQUEST": "true"} if hx else {}))
    assert response.status_code == 200
    body = response.content.decode()
    assert 'id="table"' in body and "Alice's turn" in body
    assert ("<!doctype html>" in body) == (not hx)
    assert "HX-Request" in response.headers["Vary"]
    assert controls(response)[0][0]["key"] == "draw"


def test_htmx_action_and_stale_notice(client, market):
    session = start(client, market)
    url = reverse("designer:session_act", args=[session.pk])
    action = services.legal_actions_for(session)[0]["action"]
    data = {"action": json.dumps(action), "expected_version": 0}
    response = client.post(url, data, HTTP_HX_REQUEST="true")
    assert response.status_code == 200
    assert "<html" not in response.content.decode()
    assert "Main" in response.content.decode()
    assert all(version == 1 for _, version in controls(response))
    response = client.post(url, data, HTTP_HX_REQUEST="true")
    assert response.status_code == 200
    assert "out of date" in response.content.decode()
    assert all(version == 1 for _, version in controls(response))
    session.refresh_from_db()
    assert session.version == 1 and session.events.count() == 1


@pytest.mark.parametrize("action,version", [('{"key":"nope","seat_index":0}', "0"),
                                            ('[]', '0'), ('{', '0'), ('{}', 'bad')])
def test_invalid_action_refreshes_without_write(client, market, action, version):
    session = start(client, market)
    response = client.post(reverse("designer:session_act", args=[session.pk]),
                           {"action": action, "expected_version": version},
                           HTTP_HX_REQUEST="true")
    assert response.status_code == 200
    assert 'role="alert"' in response.content.decode()
    session.refresh_from_db()
    assert session.version == 0 and not session.events.exists()


@pytest.mark.parametrize("names,seed", [("Alice", ""), ("A\n\nB", ""),
                                        ("A\nB", str(2**63)), ("A\nB", "bad")])
def test_start_validation(client, market, names, seed):
    response = client.post(reverse("designer:playtest", args=[market.slug]),
                           {"seat_names": names, "seed": seed}, HTTP_HX_REQUEST="true")
    assert response.status_code == 200
    assert 'class="errorlist"' in response.content.decode()
    assert not models.GameSession.objects.exists()


def test_market_race_to_win_from_rendered_controls(client, market):
    session = start(client, market)
    response = client.get(reverse("designer:session", args=[session.pk]))
    for _ in range(40):
        buttons = controls(response)
        if not buttons:
            break
        # These choices come only from controls available to the browser.
        action, version = min(buttons, key=lambda item:
                              ["draw", "buy", "play", "work", "pass"].index(item[0]["key"]))
        response = client.post(reverse("designer:session_act", args=[session.pk]),
                               {"action": json.dumps(action), "expected_version": version},
                               HTTP_HX_REQUEST="true")
        assert response.status_code == 200
    session.refresh_from_db()
    assert session.status == "finished" and session.winner_seat == 0
    assert "Winner: Alice" in response.content.decode()
    assert not controls(response)


def test_methods_missing_session_and_csrf(client, market):
    session = start(client, market)
    url = reverse("designer:session_act", args=[session.pk])
    assert client.get(url).status_code == 405
    assert client.get("/sessions/999999/").status_code == 404
    assert client.post("/sessions/999999/act/").status_code == 404
    protected = Client(enforce_csrf_checks=True)
    assert protected.post(url, {}).status_code == 403
    page = protected.get(reverse("designer:session", args=[session.pk]))
    action, version = controls(page)[0]
    response = protected.post(url, {"action": json.dumps(action), "expected_version": version},
                              HTTP_X_CSRFTOKEN=protected.cookies["csrftoken"].value,
                              HTTP_HX_REQUEST="true")
    assert response.status_code == 200


def test_board_pieces_and_plain_post(client, market):
    board = services.save_design(models.BoardDefinition(game=market, name="Track", width=2,
                                                        height=1))
    services.save_design(models.Space(board=board, key="start", label="Start", x=0, y=0))
    piece = services.save_design(models.PieceTemplate(
        game=market, name="Runner", count_per_player=1))
    draw = market.actions.get(key="draw")
    draw.effects = [{"type": "place_piece", "template": str(piece.pk),
                     "to": f"{board.pk}:start"}]
    services.save_design(draw)
    session = start(client, market)
    response = client.get(reverse("designer:session", args=[session.pk]))
    body = response.content.decode()
    assert 'class="play-board"' in body and "Start" in body
    assert "Unplaced: Runner" in body and "Bob" in body
    action, version = controls(response)[0]
    response = client.post(reverse("designer:session_act", args=[session.pk]),
                           {"action": json.dumps(action), "expected_version": version})
    assert response.status_code == 200
    assert "<!doctype html>" in response.content.decode()
    assert all(version == 1 for _, version in controls(response))
    cells = response.context["table"]["boards"][0]["cells"]
    assert cells[0]["pieces"][0]["name"] == "Runner"
    assert cells[0]["pieces"][0]["owner_name"] == "Alice"


def test_invalid_design_shows_start_error(client, market):
    market.win_conditions = [{"type": "unknown"}]
    services.save_design(market)
    response = client.post(reverse("designer:playtest", args=[market.slug]),
                           {"seat_names": "Alice\nBob"})
    assert response.status_code == 200
    assert 'class="errorlist nonfield"' in response.content.decode()
    assert not models.GameSession.objects.exists()


def test_projection_does_not_render_other_hands_or_raw_log(client, market):
    # Distinct names let the HTML reveal accidental rendering of opponents' cards.
    private_card = services.save_design(models.CardTemplate(game=market, name="Private secret"))
    # Freeze a new deal with unique cards via the public design and session services.
    deck = market.decks.get(key="main")
    for entry in deck.entries.all():
        services.delete_design(entry)
    services.save_design(models.DeckEntry(deck=deck, card=private_card, count=1))
    services.save_design(models.DeckEntry(deck=deck, card=market.cards.get(name="Trade"), count=8))
    session = services.start_session(market, ["<script>Alice</script>", "Bob"], seed=7)
    response = client.get(reverse("designer:session", args=[session.pk]))
    projection = services.session_view(session)
    assert response.context["table"]["hand"] == projection["hand"]
    for name in ["Trade", "Private secret"]:
        assert response.content.decode().count(f"<h3>{name}</h3>") == sum(
            card["name"] == name for card in projection["hand"])
    assert "<script>Alice</script>" not in response.content.decode()
    assert "&lt;script&gt;Alice&lt;/script&gt;" in response.content.decode()
    assert "state" not in response.context["table"]
    assert "events" not in response.context["table"]
