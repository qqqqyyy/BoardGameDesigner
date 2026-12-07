"""Exercise portable design boundaries, including rollback of replacement deletes."""
import json
import re
from copy import deepcopy
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError

from games import models as m
from games.exceptions import GameFileError
from games.services import delete_game, export_game, import_game, start_session, validate_game

pytestmark = pytest.mark.django_db
FIXTURE = Path(__file__).parent / "fixtures" / "market-race.json"


@pytest.fixture
def data():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_fixture_matches_seed_and_is_playable(data):
    call_command("seed_example", stdout=StringIO())
    original = m.GameDefinition.objects.get(slug="market-race")
    assert export_game(original) == data
    delete_game(original)
    game = import_game(data)
    assert validate_game(game) == []
    assert export_game(game) == data
    assert start_session(game, ["Ada", "Ben"], seed=7).version == 0


def test_roundtrip_all_design_relations_and_references(data):
    data["boards"] = [{"name": "Town", "layout": "graph", "width": 2, "height": 1,
                       "spaces": [{"key": key, "label": key, "x": x, "y": 0, "attributes": {}}
                                  for x, key in enumerate(["a", "b"])], "links": [["a", "b"]]}]
    data["pieces"] = [{"name": "Wagon", "attributes": {}, "owner_kind": "player",
                       "count_per_player": 1}]
    data["cards"][0]["effects"] += [
        {"type": "discard", "card": "Trade", "to": "discard"},
        {"type": "place_piece", "template": "Wagon", "to": "Town:a"},
        {"type": "move_piece", "piece": "chosen", "to": "Town:b", "any": True},
    ]
    original_data = deepcopy(data)
    first = import_game(data)
    assert data == original_data
    assert validate_game(first) == []
    session = start_session(first, ["A", "B"], seed=0)
    payload = export_game(first)
    old_pk = first.pk
    delete_game(first)
    second = import_game(payload)
    assert second.pk != old_pk
    assert export_game(second) == payload == data
    assert not m.GameSession.objects.filter(pk=session.pk).exists()
    effect = second.cards.get().effects[2]
    assert effect["template"] == str(second.pieces.get().pk)
    assert effect["to"] == f"{second.boards.get().pk}:a"
    assert validate_game(second) == []


@pytest.mark.parametrize(("path", "value", "message"), [
    (("format",), "other/2", "format"),
    (("name",), "", "name"),
    (("slug",), "bad slug", "slug"),
    (("min_players",), True, "min_players"),
    (("max_players",), 1, "max_players"),
    (("cards",), {}, "cards"),
    (("cards", 0), None, "cards[0]"),
    (("cards", 0, "effects"), {}, "effects"),
    (("cards", 0, "effects"), [{"type": "bogus"}], "effect"),
    (("cards", 0, "effects"), [None], "effect"),
    (("cards", 0, "effects"), [{"type": "draw", "deck": "missing"}], "Draw"),
    (("cards", 0, "effects"), [{"type": "gain", "counter": "gold", "amount": True}], "Counter"),
    (("cards", 0, "effects"), [{"type": "discard", "card": "absent", "to": "main"}], "Discard"),
    (("cards", 0, "effects"), [{"type": "move_piece", "piece": "chosen", "to": "absent"}], "Move"),
    (("cards", 0, "effects"), [{"type": "place_piece", "template": "absent", "to": "x"}], "Place"),
    (("cards", 0, "attributes", "cost"), "two", "cost"),
    (("cards", 0, "attributes", "unknown"), 2, "Unknown attribute"),
    (("attributes", 0, "type"), "float", "type"),
    (("attributes", 0, "default"), False, "expected text"),
    (("decks", 0, "scope"), "global", "scope"),
    (("decks", 0, "cards", 0, "card"), "absent", "existing card"),
    (("decks", 0, "cards", 0, "count"), 0, "count"),
    (("decks", 0, "cards", 0, "count"), 1.5, "count"),
    (("actions", 0, "kind"), "bad", "kind"),
    (("actions", 0, "params"), [], "params"),
    (("actions", 0, "params", "cost"), {"gold": -1}, "cost"),
    (("phases", 0, "max_actions"), None, "max_actions"),
    (("phases", 0, "allowed_actions"), ["absent"], "allowed_actions"),
    (("phases", 0, "allowed_actions"), [["draw"]], "allowed_actions"),
    (("setup", "hand_size"), -1, "hand_size"),
    (("setup", "draw_deck"), "absent", "draw_deck"),
    (("setup", "counters"), {"gold": True}, "counters"),
    (("win_conditions",), [None], "Win conditions"),
    (("win_conditions",), [{"type": "bad"}], "win condition"),
    (("win_conditions",), [{"type": "counter_at_least", "counter": "vp", "value": "10"}], "threshold"),
])
def test_invalid_values_have_context_and_write_nothing(data, path, value, message):
    parent = data
    for key in path[:-1]:
        parent = parent[key]
    parent[path[-1]] = value
    with pytest.raises(GameFileError, match=re.escape(message)) as exc:
        import_game(data)
    assert exc.value.problems
    assert not m.GameDefinition.objects.exists()


def test_collects_independent_errors_before_any_write(data, django_assert_num_queries):
    data["slug"] = "not valid"
    data["cards"][0]["effects"] = [{"type": "bad"}, {"type": "gain"}]
    data["decks"][0]["cards"][0] = {"card": "absent", "count": 0}
    data["phases"][0]["allowed_actions"] = ["missing"]
    with django_assert_num_queries(1), pytest.raises(GameFileError) as exc:
        import_game(data)
    for message in ("slug", "effect", "Counter", "count", "existing card", "allowed_actions"):
        assert message in str(exc.value)
    assert len(exc.value.problems) >= 6


@pytest.mark.parametrize("value", [None, [], "game", 1, True])
def test_non_object_document(value):
    with pytest.raises(GameFileError, match="object"):
        import_game(value)


def test_missing_fields_and_optional_description(data):
    del data["description"]
    assert import_game(data).description == ""
    delete_game(m.GameDefinition.objects.get())
    del data["cards"][0]["text"]
    del data["boards"]
    with pytest.raises(GameFileError) as exc:
        import_game(data)
    assert "text" in str(exc.value) and "boards" in str(exc.value)


@pytest.mark.parametrize("section", ["cards", "decks", "actions", "attributes"])
def test_duplicate_identifiers(data, section):
    data[section].append(deepcopy(data[section][0]))
    with pytest.raises(GameFileError, match="Duplicate"):
        import_game(data)


@pytest.mark.parametrize("section", ["cards", "actions"])
@pytest.mark.parametrize("invalid_index", [0, 1])
def test_duplicates_do_not_hide_semantic_errors(data, section, invalid_index):
    data[section] = [deepcopy(data[section][0]), deepcopy(data[section][0])]
    row = data[section][invalid_index]
    row["effects"] = [{"type": "bogus"}]
    if section == "actions":
        row["params"] = {"cost": {"gold": -1}, "filter": [], "any": "yes"}
        row["kind"] = "draw"
        row["params"]["deck"] = "missing"
    with pytest.raises(GameFileError) as exc:
        import_game(data)
    assert "Duplicate" in str(exc.value)
    assert "Unknown or malformed effect" in str(exc.value)
    if section == "actions":
        for message in ("cost", "filter", "boolean", "Draw"):
            assert message in str(exc.value)
    assert not m.GameDefinition.objects.exists()


def _deep_document(data):
    """Build valid JSON that parses but exceeds recursive copying's stack budget."""
    return json.dumps(data)[:-1] + ', "extra": ' + '[' * 600 + '0' + ']' * 600 + '}'


@pytest.mark.parametrize("replace", [False, True])
def test_excessive_nesting_is_a_service_error_before_writes(data, replace,
                                                          django_assert_num_queries):
    game = import_game(data)
    session = start_session(game, ["A", "B"], seed=1)
    document = json.loads(_deep_document(data))
    with django_assert_num_queries(0), pytest.raises(GameFileError, match="nesting is too deep"):
        import_game(document, replace=replace)
    assert export_game(m.GameDefinition.objects.get(pk=game.pk)) == data
    assert m.GameSession.objects.filter(pk=session.pk).exists()


@pytest.mark.parametrize("hx", [False, True])
def test_deep_upload_reports_problem_and_preserves_replaced_game(data, client, hx):
    """Exercise the service error through Django's multipart and HTMX adapters."""
    game = import_game(data)
    session = start_session(game, ["A", "B"], seed=1)
    upload = SimpleUploadedFile("game.json", _deep_document(data).encode(),
                                content_type="application/json")
    response = client.post("/games/import/", {"file": upload, "replace": "on"},
                           **({"HTTP_HX_REQUEST": "true"} if hx else {}))
    assert response.status_code == 200
    assert b"nesting is too deep" in response.content
    assert response.context["problems"]
    assert export_game(m.GameDefinition.objects.get(pk=game.pk)) == data
    assert m.GameSession.objects.filter(pk=session.pk).exists()


def test_choice_required_and_nested_board_errors(data):
    data["attributes"] = [{"applies_to": "card", "key": "class", "label": "Class",
                           "type": "choice", "choices": ["build"], "default": None,
                           "required": True}]
    data["cards"][0]["attributes"] = {}
    data["boards"] = [{"name": "Town", "layout": "grid", "width": 2, "height": 2,
                       "spaces": [{"key": "a", "label": "", "x": 0, "y": 0,
                                   "attributes": {}}], "links": [["a", "missing"], ["a"]]}]
    with pytest.raises(GameFileError) as exc:
        import_game(data)
    assert "required attribute" in str(exc.value)
    assert "links[0]" in str(exc.value) and "links[1]" in str(exc.value)
    data["cards"][0]["attributes"] = {"class": "trade"}
    with pytest.raises(GameFileError, match="configured choices"):
        import_game(data)


def test_conflict_replace_and_failed_replace_preserve_sessions(data):
    game = import_game(data)
    session = start_session(game, ["A", "B"], seed=1)
    with pytest.raises(GameFileError, match="already exists"):
        import_game(data)
    broken = deepcopy(data)
    broken["cards"][0]["effects"] = [{"type": "bad"}]
    with pytest.raises(GameFileError):
        import_game(broken, replace=True)
    assert export_game(game) == data
    assert m.GameSession.objects.filter(pk=session.pk).exists()
    with (patch("games.gamefile._persist", side_effect=IntegrityError("test rollback")),
          pytest.raises(GameFileError, match="conflict")):
        import_game(data, replace=True)
    assert m.GameSession.objects.filter(pk=session.pk).exists()
    assert export_game(game) == data
    other = import_game({**data, "slug": "other"})
    new = import_game(data, replace=True)
    assert new.pk != game.pk
    assert not m.GameSession.objects.filter(pk=session.pk).exists()
    assert export_game(new) == data
    assert m.GameDefinition.objects.filter(pk=other.pk).exists()


def test_commands(data, tmp_path):
    call_command("import_game", str(FIXTURE), stdout=StringIO())
    output = StringIO()
    call_command("export_game", "market-race", stdout=output)
    assert json.loads(output.getvalue()) == data
    path = tmp_path / "game.json"
    call_command("export_game", "market-race", "-o", str(path))
    assert json.loads(path.read_text(encoding="utf-8")) == data
    with pytest.raises(CommandError, match="already exists"):
        call_command("import_game", str(path))
    call_command("import_game", str(path), "--replace", stdout=StringIO())
    delete_game(m.GameDefinition.objects.get(slug="market-race"))
    call_command("import_game", str(path), stdout=StringIO())
    assert export_game(m.GameDefinition.objects.get()) == data
    with pytest.raises(CommandError, match="No game"):
        call_command("export_game", "absent")
    with pytest.raises(CommandError):
        call_command("import_game", str(tmp_path / "absent.json"))
    path.write_text("not json", encoding="utf-8")
    with pytest.raises(CommandError, match="Expecting value"):
        call_command("import_game", str(path))
    path.write_bytes(b"\xff")
    with pytest.raises(CommandError):
        call_command("import_game", str(path))
    with pytest.raises(CommandError):
        call_command("export_game", "market-race", "-o", str(tmp_path / "missing" / "file"))

@pytest.mark.parametrize("path", [
    (key,) for key in ("format", "name", "slug", "min_players", "max_players", "setup",
                       "win_conditions", "attributes", "cards", "decks", "boards", "pieces",
                       "actions", "phases")
] + [(section, 0, key) for section, keys in {
    "attributes": "applies_to key label type choices default required",
    "cards": "name text attributes effects",
    "decks": "key name scope role cards",
    "actions": "key label kind params effects",
    "phases": "order name allowed_actions end_condition max_actions",
}.items() for key in keys.split()])
def test_every_required_field(data, path):
    parent = data
    for key in path[:-1]:
        parent = parent[key]
    del parent[path[-1]]
    with pytest.raises(GameFileError) as exc:
        import_game(data)
    assert path[-1] in str(exc.value)
    assert not m.GameDefinition.objects.exists()


def test_invalid_parent_does_not_hide_nested_or_effect_errors(data):
    data["cards"][0]["name"] = None
    data["cards"][0]["effects"] = [{"type": "bogus"}]
    data["decks"][0]["scope"] = "invalid"
    data["decks"][0]["cards"][0]["count"] = 0
    with pytest.raises(GameFileError) as exc:
        import_game(data)
    for message in ("name", "effect", "scope", "count"):
        assert message in str(exc.value)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), object()])
def test_non_json_values(data, value):
    data["setup"]["extra"] = value
    with pytest.raises(GameFileError, match="valid JSON"):
        import_game(data)


def test_defaults_are_checked_without_changing_exported_attributes(data):
    data["cards"][0]["attributes"] = {}
    game = import_game(data)
    assert export_game(game) == data
    assert validate_game(game) == []
    # validate_game cleans freshly queried instances, not the stored design.
    assert export_game(game) == data


def test_unknown_fields_cannot_assign_ownership_or_ids(data):
    data["id"] = 1000
    data["owner_id"] = 1000
    data["cards"][0]["id"] = 2000
    game = import_game(data)
    assert game.pk != 1000 and game.owner_id is None
    assert game.cards.get().pk != 2000
    exported = export_game(game)
    assert "id" not in exported and "owner_id" not in exported
    exported["setup"]["counters"]["gold"] = 999
    assert game.setup["counters"]["gold"] == 0


def test_incomplete_but_valid_draft_can_be_backed_up(data):
    for section in ("cards", "attributes", "decks", "boards", "pieces", "actions", "phases"):
        data[section] = []
    data["setup"] = {}
    data["win_conditions"] = []
    game = import_game(data)
    assert export_game(game) == data
    assert "Game has no phases." in validate_game(game)


def test_unsaved_and_ambiguous_export_errors(data):
    with pytest.raises(GameFileError, match="Save"):
        export_game(m.GameDefinition(name="Unsaved"))
    game = import_game(data)
    m.CardTemplate.objects.create(game=game, name="Trade")
    with pytest.raises(GameFileError, match="Duplicate"):
        export_game(game)

@pytest.mark.parametrize("slug", ["new", "import"])
def test_reserved_slugs(data, slug):
    data["slug"] = slug
    with pytest.raises(GameFileError, match="reserved"):
        import_game(data)


@pytest.mark.parametrize("effects", [None, {}, [None], [{"type": "move_piece", "to": []}]])
def test_invalid_stored_effects_export_as_domain_errors(data, effects):
    game = import_game(data)
    # Direct ORM writes bypass model.clean; an export still reports domain errors.
    if effects is None:
        effects = [None]
    game.cards.update(effects=effects)
    with pytest.raises(GameFileError):
        export_game(game)
