"""Domain tests use a real test database to exercise constraints and relations."""
import json

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from games import models as m
from games.attributes import validate_attributes
from games.services import compile_ruleset, delete_design, save_design, validate_game

pytestmark = pytest.mark.django_db


@pytest.fixture
def game():
    return save_design(m.GameDefinition(name="Small game", slug="small"))


def attribute(game, **kwargs):
    values = {"game": game, "applies_to": "card", "key": "power", "label": "Power", "type": "int"}
    values.update(kwargs)
    return save_design(m.AttributeDefinition(**values))


@pytest.mark.parametrize("kind,value", [("int", 2), ("text", "hello"), ("bool", False),
                                        ("choice", "mage")])
def test_attribute_types(game, kind, value):
    attribute(game, type=kind, choices=["mage"] if kind == "choice" else [])
    assert validate_attributes(game, "card", {"power": value}) == {"power": value}


@pytest.mark.parametrize("kind,value", [("int", True), ("int", "2"), ("int", 1.5),
                                        ("text", 1), ("bool", 0), ("choice", "rogue"),
                                        ("text", None)])
def test_attribute_bad_types(game, kind, value):
    attribute(game, type=kind, choices=["mage"] if kind == "choice" else [])
    with pytest.raises(ValidationError):
        validate_attributes(game, "card", {"power": value})


@pytest.mark.parametrize("kind,default", [("int", 0), ("bool", False), ("text", "")])
def test_defaults_are_copied_and_satisfy_required(game, kind, default):
    attribute(game, type=kind, default=default, required=True)
    original = {}
    assert validate_attributes(game, "card", original) == {"power": default}
    assert original == {}
    card = save_design(m.CardTemplate(game=game, name="Card"))
    card.refresh_from_db()
    assert card.attributes == {"power": default}


def test_required_unknown_and_container(game):
    attribute(game, required=True)
    for data in ({}, {"power": 1, "typo": 2}, [], None):
        with pytest.raises(ValidationError):
            validate_attributes(game, "card", data)


def test_schema_default_and_choice_validation(game):
    for kwargs in ({"default": "wrong"}, {"type": "choice"},
                   {"type": "choice", "choices": [1]},
                   {"type": "choice", "choices": ["a"], "default": "b"}):
        with pytest.raises(ValidationError):
            attribute(game, **kwargs)


@pytest.mark.parametrize("scope", ["card", "piece", "space"])
def test_models_clean_use_scoped_schema(game, scope):
    attribute(game, applies_to=scope, required=True)
    board = save_design(m.BoardDefinition(game=game, name="Board"))
    obj = {"card": m.CardTemplate(game=game, name="Card"),
           "piece": m.PieceTemplate(game=game, name="Pawn"),
           "space": m.Space(board=board, key="home")}[scope]
    with pytest.raises(ValidationError, match="required"):
        obj.full_clean()
    obj.attributes = {"power": 1}
    save_design(obj)


def test_unique_and_check_constraints(game):
    deck = save_design(m.DeckDefinition(game=game, key="main", name="Main"))
    card = save_design(m.CardTemplate(game=game, name="Card"))
    board = save_design(m.BoardDefinition(game=game, name="Board"))
    attribute(game)
    save_design(m.Space(board=board, key="a"))
    save_design(m.ActionDefinition(game=game, key="pass", label="Pass", kind="pass"))
    save_design(m.DeckEntry(deck=deck, card=card))
    invalid = [
        m.GameDefinition(name="Duplicate", slug=game.slug),
        m.GameDefinition(name="Bad range", slug="bad", min_players=4, max_players=2),
        m.GameDefinition(name="Zero", slug="zero", min_players=0),
        m.AttributeDefinition(game=game, applies_to="card", key="power", label="P", type="int"),
        m.DeckDefinition(game=game, key="main", name="Duplicate"),
        m.DeckEntry(deck=deck, card=card),
        m.DeckEntry(deck=deck, card=card, count=0),
        m.Space(board=board, key="a"),
        m.ActionDefinition(game=game, key="pass", label="Pass", kind="pass"),
        m.BoardDefinition(game=game, name="Zero", width=0),
        m.PhaseDefinition(game=game, name="Bad", max_actions=0),
    ]
    for obj in invalid:
        with pytest.raises(IntegrityError), transaction.atomic():
            obj.save()  # Deliberately bypass clean to prove database enforcement.


def test_cross_game_relations_rejected(game):
    other = save_design(m.GameDefinition(name="Other", slug="other"))
    deck = save_design(m.DeckDefinition(game=game, key="main", name="Main"))
    card = save_design(m.CardTemplate(game=other, name="Other"))
    with pytest.raises(ValidationError):
        save_design(m.DeckEntry(deck=deck, card=card))
    board = save_design(m.BoardDefinition(game=game, name="B"))
    other_board = save_design(m.BoardDefinition(game=other, name="B"))
    a = save_design(m.Space(board=board, key="a"))
    b = save_design(m.Space(board=other_board, key="b"))
    with pytest.raises(ValidationError):
        save_design(m.SpaceLink(board=board, a=a, b=b))
    action = save_design(m.ActionDefinition(game=other, key="pass", label="Pass", kind="pass"))
    phase = m.PhaseDefinition(game=game, name="Main")
    with pytest.raises(ValidationError):
        save_design(phase, allowed_actions=[action])
    assert not game.phases.exists()


def test_validation_required_cases(game):
    assert any("no phases" in p for p in validate_game(game))
    phase = save_design(m.PhaseDefinition(game=game, name="Main"))
    assert any("no actions" in p for p in validate_game(game))
    action = save_design(m.ActionDefinition(game=game, key="pass", label="Pass", kind="pass"))
    save_design(phase, allowed_actions=[action])
    assert validate_game(game) == []
    game.setup = {"draw_deck": "missing"}
    assert any("missing draw deck" in p for p in validate_game(game))
    game.min_players = 5
    game.max_players = 2
    assert any("min players" in p for p in validate_game(game))


def test_schema_changes_are_rechecked(game):
    save_design(m.CardTemplate(game=game, name="Old card"))
    attribute(game, required=True)
    assert any("required attribute" in p for p in validate_game(game))


def test_compile_complete_json_snapshot(game):
    attribute(game, default=2)
    card = save_design(m.CardTemplate(game=game, name="Mage", effects=[{"type": "end_phase"}]))
    deck = save_design(m.DeckDefinition(game=game, key="main", name="Main"))
    save_design(m.DeckEntry(deck=deck, card=card, count=3))
    board = save_design(m.BoardDefinition(game=game, name="Map", layout="graph"))
    a = save_design(m.Space(board=board, key="a"))
    b = save_design(m.Space(board=board, key="b"))
    save_design(m.SpaceLink(board=board, a=a, b=b))
    piece = save_design(m.PieceTemplate(game=game, name="Pawn"))
    action = save_design(m.ActionDefinition(game=game, key="pass", label="Pass", kind="pass"))
    save_design(m.PhaseDefinition(game=game, name="Later", order=2), allowed_actions=[action])
    save_design(m.PhaseDefinition(game=game, name="First", order=1), allowed_actions=[action])
    game.setup = {"draw_deck": "main", "hand_size": 1}
    save_design(game)
    rules = compile_ruleset(game)
    assert json.loads(json.dumps(rules)) == rules
    assert rules["cards"][str(card.pk)]["attributes"] == {"power": 2}
    assert rules["decks"]["main"]["entries"] == [{"card": str(card.pk), "count": 3}]
    assert rules["boards"][str(board.pk)]["links"] == [{"a": "a", "b": "b"}]
    assert rules["pieces"][str(piece.pk)]["name"] == "Pawn"
    assert rules["actions"]["pass"]["kind"] == "pass"
    assert [p["name"] for p in rules["phases"]] == ["First", "Later"]
    assert rules["phases"][0]["allowed_actions"] == ["pass"]
    rules["setup"]["hand_size"] = 99
    assert game.setup["hand_size"] == 1
    card.name = "Changed"
    save_design(card)
    assert rules["cards"][str(card.pk)]["name"] == "Mage"
    delete_design(deck)
    assert not m.DeckEntry.objects.exists()


def test_after_actions_needs_limit(game):
    with pytest.raises(ValidationError, match="Required"):
        save_design(m.PhaseDefinition(game=game, name="Main", end_condition="after_actions"))


def test_admin_phase_form_rejects_foreign_actions(game):
    from games.admin import PhaseAdminForm

    other = save_design(m.GameDefinition(name="Other", slug="other"))
    action = save_design(m.ActionDefinition(game=other, key="pass", label="Pass", kind="pass"))
    form = PhaseAdminForm(data={"game": game.pk, "name": "Main", "order": 0,
                               "end_condition": "on_pass", "allowed_actions": [action.pk]})
    assert not form.is_valid()
    assert "allowed_actions" in form.errors


def test_validate_reports_bad_json_without_crashing(game):
    # JSONField permits arrays but the domain requires setup to be an object.
    game.setup = []
    assert any("setup" in p.lower() or "dict" in p for p in validate_game(game))
