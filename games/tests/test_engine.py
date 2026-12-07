"""Engine tests need no database: JSON rules are the complete dependency."""
import ast
import json
from copy import deepcopy
from pathlib import Path

import pytest

from games.engine import Action, GameState, IllegalAction, apply_action, legal_actions, new_game
from games.engine.rules import adjacent


@pytest.fixture
def rules():
    return {
        "setup": {"hand_size": 1, "draw_deck": "main", "counters": {"gold": 0, "vp": 0}},
        "cards": {str(i): {"name": str(i), "attributes": {"class": "trade"},
                          "effects": [{"type": "gain", "counter": "gold", "amount": i}]}
                  for i in range(1, 5)},
        "decks": {"main": {"scope": "shared", "role": "draw", "entries": [
            {"card": str(i), "count": 4} for i in range(1, 5)]},
            "discard": {"scope": "shared", "role": "discard", "entries": []}},
        "pieces": {"pawn": {"owner_kind": "player", "count_per_player": 1}},
        "boards": {"b": {"layout": "grid", "spaces": {
            "a": {"x": 0, "y": 0}, "b": {"x": 1, "y": 0}, "c": {"x": 2, "y": 0}},
            "links": []}},
        "actions": {
            "play": {"kind": "play_card", "params": {}, "effects": []},
            "draw": {"kind": "draw", "params": {"deck": "main"}, "effects": []},
            "pass": {"kind": "pass", "params": {}, "effects": []},
            "custom": {"kind": "custom", "params": {}, "effects": []}},
        "phases": [{"allowed_actions": ["draw"], "end_condition": "after_actions", "max_actions": 1},
                   {"allowed_actions": ["play", "custom", "pass"], "end_condition": "on_pass"}],
        "win_conditions": [{"type": "counter_at_least", "counter": "vp", "value": 10}],
    }


def test_purity():
    for path in (Path(__file__).parents[1] / "engine").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                assert all(not alias.name.startswith("django") for alias in node.names)
            if isinstance(node, ast.ImportFrom):
                assert not (node.module or "").startswith("django")


def test_deterministic_round_trip_and_immutable(rules):
    first, second = new_game(rules, ["A", "B"], 123), new_game(rules, ["A", "B"], 123)
    before_rules = deepcopy(rules)
    for _ in range(20):
        before = first.to_dict()
        action = legal_actions(rules, first)[0]
        first, events = apply_action(rules, first, action)
        second, repeated = apply_action(rules, second, Action.from_dict(action.to_dict()))
        assert first == second
        assert events == repeated
        assert GameState.from_dict(json.loads(json.dumps(first.to_dict()))) == first
        assert first.to_dict() != before
    assert rules == before_rules


def test_rotation_and_illegal(rules):
    state = new_game(rules, ["A", "B"], 1)
    original = state.to_dict()
    for action in [Action("play", 0, {"card": "1"}), Action("draw", 1),
                   Action("missing", 0), Action("draw", 0, {"extra": 1})]:
        with pytest.raises(IllegalAction):
            apply_action(rules, state, action)
        assert state.to_dict() == original
    for seat in [0, 1]:
        state, _ = apply_action(rules, state, Action("draw", seat))
        assert state.phase_index == 1 and state.actions_this_phase == 0
        state, _ = apply_action(rules, state, Action("pass", seat))
    assert (state.turn, state.active_seat, state.phase_index) == (3, 0, 0)


@pytest.mark.parametrize("spec", [
    {"type": "gain", "counter": "gold", "amount": -2},
    {"type": "set_counter", "counter": "gold", "value": 7},
    {"type": "draw", "deck": "main", "count": 2},
    {"type": "place_piece", "template": "pawn", "to": "b:a"},
    {"type": "end_phase"}, {"type": "end_turn"},
])
def test_effects(rules, spec):
    rules["actions"]["custom"]["effects"] = [spec]
    state = new_game(rules, ["A", "B"], 0)
    state.phase_index = 1
    result, _ = apply_action(rules, state, Action("custom", 0))
    kind = spec["type"]
    if kind in {"gain", "set_counter"}:
        assert result.players[0].counters["gold"] == spec.get("amount", spec.get("value"))
    elif kind == "draw":
        assert len(result.players[0].hand) == 3 and result.rng_counter == 4
    elif kind == "place_piece":
        assert len(result.pieces) == 3 and result.pieces["piece-2"]["space"] == "b:a"
    else:
        assert result.active_seat == 1 and result.phase_index == 0


def test_card_effect_order_and_discard_once(rules):
    rules["cards"]["1"]["effects"] = [
        {"type": "set_counter", "counter": "gold", "value": 4},
        {"type": "discard", "card": "self", "to": "discard"}]
    rules["actions"]["play"]["effects"] = [{"type": "gain", "counter": "gold", "amount": 2}]
    state = new_game(rules, ["A", "B"], 0)
    state.phase_index, state.players[0].hand = 1, ["1", "1"]
    result, _ = apply_action(rules, state, Action("play", 0, {"card": "1"}))
    assert result.players[0].counters["gold"] == 6
    assert result.players[0].hand == ["1"] and result.decks["discard"] == ["1"]
    assert state.players[0].hand == ["1", "1"]


def test_moves_and_adjacency(rules):
    rules["actions"]["move"] = {"kind": "move_piece", "params": {}, "effects": []}
    rules["phases"][0]["allowed_actions"] = ["move"]
    state = new_game(rules, ["A", "B"], 0)
    state.pieces["piece-0"]["space"] = "b:a"
    assert legal_actions(rules, state) == [Action("move", 0, {"piece": "piece-0", "to": "b:b"})]
    result, _ = apply_action(rules, state, legal_actions(rules, state)[0])
    assert result.pieces["piece-0"]["space"] == "b:b"
    rules["actions"]["move"]["params"]["any"] = True
    assert Action("move", 0, {"piece": "piece-0", "to": "b:c"}) in legal_actions(rules, state)
    board = rules["boards"]["b"]
    board["layout"], board["links"] = "graph", [{"a": "a", "b": "c"}]
    assert adjacent(rules, "b:c", "b:a") and not adjacent(rules, "b:a", "b:b")
    board["layout"] = "hex"
    board["spaces"]["c"] = {"x": 1, "y": -1}
    assert adjacent(rules, "b:a", "b:c")


def test_win_cost_and_finished(rules):
    rules["actions"]["custom"].update(params={"cost": {"gold": 2}}, effects=[
        {"type": "gain", "counter": "vp", "amount": 10}])
    state = new_game(rules, ["A", "B"], 0)
    state.phase_index = 1
    assert Action("custom", 0) not in legal_actions(rules, state)
    state.players[0].counters["gold"] = 2
    result, _ = apply_action(rules, state, Action("custom", 0))
    assert result.finished and result.winner == 0
    assert result.players[0].counters["gold"] == 0
    assert legal_actions(rules, result) == []
    with pytest.raises(IllegalAction):
        apply_action(rules, result, Action("pass", 0))


def test_per_player_draw_and_deck_win(rules):
    rules["decks"]["main"]["scope"] = "per_player"
    rules["win_conditions"] = [{"type": "deck_empty", "deck": "main", "winner": "highest",
                                 "counter": "vp"}]
    state = new_game(rules, ["A", "B"], 0)
    assert len(state.decks["main:0"]) == len(state.decks["main:1"]) == 15
    state.decks["main:0"] = state.decks["main:1"] = []
    state.players[1].counters["vp"] = 2
    result, _ = apply_action(rules, state, Action("draw", 0))
    assert result.finished and result.winner == 1
    assert result.rng_counter == state.rng_counter + 1


def test_end_effect_does_not_double_advance(rules):
    rules["actions"]["draw"]["effects"] = [{"type": "end_phase"}]
    result, _ = apply_action(rules, new_game(rules, ["A", "B"], 0), Action("draw", 0))
    assert (result.phase_index, result.active_seat) == (1, 0)
