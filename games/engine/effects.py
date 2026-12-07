"""Registry handlers mutate only the engine's private working copy."""
import random

from .actions import IllegalAction
from .rules import adjacent, spaces

REGISTRY = {}


def effect(name):
    def register(handler):
        REGISTRY[name] = handler
        return handler
    return register


def deck_key(ruleset, key, seat):
    if key not in ruleset["decks"]:
        raise IllegalAction(f"Unknown deck: {key}")
    return f"{key}:{seat}" if ruleset["decks"][key]["scope"] == "per_player" else key


def run_effect(ruleset, state, action, spec, context, events):
    handler = REGISTRY.get(spec.get("type"))
    if handler is None:
        raise IllegalAction("Unknown effect.")
    handler(ruleset, state, action, spec, context, events)


@effect("draw")
def draw(r, s, a, e, c, events):
    key = deck_key(r, e["deck"], a.seat_index)
    for _ in range(e.get("count", 1)):
        rng = random.Random(f"{s.seed}:{s.rng_counter}")
        s.rng_counter += 1
        if s.decks[key]:
            card = s.decks[key].pop(rng.randrange(len(s.decks[key])))
            s.players[a.seat_index].hand.append(card)
            events.append({"type": "draw", "seat_index": a.seat_index, "card": card})


@effect("discard")
def discard(r, s, a, e, c, events):
    card = c.get("card") if e["card"] == "self" else e["card"]
    hand = s.players[a.seat_index].hand
    if e["card"] == "self" and (card is None or c.get("discarded")):
        raise IllegalAction("No played card is available to discard.")
    if card == c.get("card") and not c.get("discarded"):
        c["discarded"] = True
    elif card in hand:
        hand.remove(card)
    else:
        raise IllegalAction("Card is not available to discard.")
    s.decks[deck_key(r, e["to"], a.seat_index)].append(card)
    events.append({"type": "discard", "card": card, "deck": e["to"]})


@effect("gain")
def gain(r, s, a, e, c, events):
    counters = s.players[a.seat_index].counters
    counters[e["counter"]] = counters.get(e["counter"], 0) + e["amount"]
    events.append({"type": "gain", "seat_index": a.seat_index, **e})


@effect("set_counter")
def set_counter(r, s, a, e, c, events):
    s.players[a.seat_index].counters[e["counter"]] = e["value"]
    events.append({"seat_index": a.seat_index, **e})


@effect("move_piece")
def move_piece(r, s, a, e, c, events):
    pid = a.params.get("piece") if e["piece"] == "chosen" else e["piece"]
    target = a.params.get("to") if e["to"] == "chosen" else e["to"]
    piece = s.pieces.get(pid)
    if (piece is None or piece["owner"] not in (None, a.seat_index)
            or target not in spaces(r)
            or (not e.get("any", False) and not adjacent(r, piece["space"], target))):
        raise IllegalAction("Piece cannot move there.")
    piece["space"] = target
    events.append({"type": "move_piece", "piece": pid, "to": target})


@effect("place_piece")
def place_piece(r, s, a, e, c, events):
    template, target = str(e["template"]), e["to"]
    if template not in r["pieces"] or target not in spaces(r):
        raise IllegalAction("Unknown piece template or space.")
    owner = a.seat_index if r["pieces"][template]["owner_kind"] == "player" else None
    pid = f"piece-{len(s.pieces)}"
    s.pieces[pid] = {"template": template, "owner": owner, "space": target}
    events.append({"type": "place_piece", "piece": pid, "to": target})


@effect("end_phase")
def end_phase(r, s, a, e, c, events):
    c.setdefault("advance", "phase")


@effect("end_turn")
def end_turn(r, s, a, e, c, events):
    c["advance"] = "turn"
