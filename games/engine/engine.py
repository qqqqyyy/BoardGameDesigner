"""Pure turn transitions: enumerate choices, validate, then copy before applying."""
from copy import deepcopy

from .actions import Action, IllegalAction
from .effects import deck_key, run_effect
from .rules import check_win, spaces
from .state import GameState, PlayerState


def new_game(ruleset, seat_names, seed):
    if not seat_names or not ruleset.get("phases"):
        raise IllegalAction("A game requires seats and phases.")
    setup = ruleset.get("setup", {})
    state = GameState(seed, [PlayerState(n, counters=deepcopy(setup.get("counters", {})))
                             for n in seat_names])
    for key, deck in ruleset.get("decks", {}).items():
        cards = [entry["card"] for entry in deck["entries"] for _ in range(entry["count"])]
        seats = range(len(seat_names)) if deck["scope"] == "per_player" else [0]
        for seat in seats:
            state.decks[deck_key(ruleset, key, seat)] = cards.copy()
    for template, piece in ruleset.get("pieces", {}).items():
        owners = range(len(seat_names)) if piece["owner_kind"] == "player" else [None]
        for owner in owners:
            for _ in range(piece["count_per_player"]):
                state.pieces[f"piece-{len(state.pieces)}"] = {
                    "template": template, "owner": owner, "space": None}
    for seat in range(len(seat_names)):
        if setup.get("hand_size", 0):
            run_effect(ruleset, state, Action("setup", seat),
                       {"type": "draw", "deck": setup["draw_deck"],
                        "count": setup["hand_size"]}, {}, [])
    return state


def _candidates(ruleset, state):
    phase = ruleset["phases"][state.phase_index]
    player = state.players[state.active_seat]
    for key in phase["allowed_actions"]:
        definition = ruleset["actions"][key]
        params = definition.get("params", {})
        if any(player.counters.get(k, 0) < v for k, v in params.get("cost", {}).items()):
            continue
        if definition["kind"] == "play_card":
            for card in dict.fromkeys(player.hand):
                attributes = ruleset["cards"][card].get("attributes", {})
                if all(attributes.get(k) == v for k, v in params.get("filter", {}).items()):
                    yield Action(key, state.active_seat, {"card": card})
        elif definition["kind"] == "move_piece":
            for pid in state.pieces:
                for target in spaces(ruleset):
                    yield Action(key, state.active_seat, {"piece": pid, "to": target})
        else:
            yield Action(key, state.active_seat)


def legal_actions(ruleset, state):
    if state.finished:
        return []
    result = []
    for action in _candidates(ruleset, state):
        try:
            _execute(ruleset, state, action)
        except IllegalAction:
            continue
        result.append(action)
    return result


def apply_action(ruleset, state, action):
    if action not in legal_actions(ruleset, state):
        raise IllegalAction("That action is not legal in this phase for this seat.")
    return _execute(ruleset, state, action)


def _execute(r, original, action):
    state = GameState.from_dict(original.to_dict())
    definition = r["actions"][action.key]
    player = state.players[action.seat_index]
    context, events = {}, [{"type": "action", **action.to_dict()}]
    for counter, amount in definition.get("params", {}).get("cost", {}).items():
        player.counters[counter] = player.counters.get(counter, 0) - amount
    kind = definition["kind"]
    if kind == "play_card":
        card = action.params["card"]
        player.hand.remove(card)
        context["card"] = card
        for spec in r["cards"][card]["effects"]:
            run_effect(r, state, action, spec, context, events)
    if kind == "move_piece":
        run_effect(r, state, action, {"type": "move_piece", "piece": "chosen", "to": "chosen",
                   "any": definition.get("params", {}).get("any", False)}, context, events)
    if kind == "draw":
        params = definition.get("params", {})
        run_effect(r, state, action, {"type": "draw", "deck": params.get(
            "deck", r.get("setup", {}).get("draw_deck")), "count": params.get("count", 1)},
            context, events)
    for spec in definition["effects"]:
        run_effect(r, state, action, spec, context, events)
    if kind == "play_card" and not context.get("discarded"):
        discard = next((k for k, d in r["decks"].items() if d["role"] == "discard"), None)
        if discard:
            run_effect(r, state, action, {"type": "discard", "card": "self", "to": discard},
                       context, events)
        else:
            player.zones.setdefault("played", []).append(context["card"])
    state.actions_this_phase += 1
    phase = r["phases"][state.phase_index]
    advance = context.get("advance")
    if ((kind == "pass" and phase["end_condition"] == "on_pass") or
            (phase["end_condition"] == "after_actions"
             and state.actions_this_phase >= phase["max_actions"])):
        advance = advance or "phase"
    if advance:
        state.phase_index = len(r["phases"]) if advance == "turn" else state.phase_index + 1
        if state.phase_index >= len(r["phases"]):
            state.phase_index = 0
            state.active_seat = (state.active_seat + 1) % len(state.players)
            state.turn += 1
        state.actions_this_phase = 0
        events.append({"type": "phase", "phase_index": state.phase_index,
                       "active_seat": state.active_seat, "turn": state.turn})
    check_win(r, state)
    if state.finished:
        events.append({"type": "win", "winner": state.winner})
    return state, events
