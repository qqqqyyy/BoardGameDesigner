"""Validate executable JSON before a draft becomes a frozen session."""
from .effects import REGISTRY
from .rules import spaces


def validate_ruleset(r, *, card_definitions=None, action_definitions=None):
    """Check every supplied definition while resolving references through the ruleset.

    File imports supply uncollapsed rows so duplicate identifiers cannot hide
    semantic errors. Compiled rulesets use their ordinary mapping values.
    """
    if card_definitions is None:
        card_definitions = r["cards"].values()
    if action_definitions is None:
        action_definitions = r["actions"].values()
    action_definitions = list(action_definitions)
    problems = []

    def integer(value, minimum=None):
        return type(value) is int and (minimum is None or value >= minimum)

    def key(value, mapping):
        return isinstance(value, str) and value in mapping

    def effect_problem(e):
        if not isinstance(e, dict) or not key(e.get("type"), REGISTRY):
            return "Unknown or malformed effect."
        kind = e["type"]
        if kind == "draw" and (not key(e.get("deck"), r["decks"])
                               or not integer(e.get("count", 1), 0)):
            return "Draw requires an existing deck and nonnegative count."
        if kind == "discard" and (not key(e.get("to"), r["decks"])
                                  or e.get("card") not in ["self", *r["cards"]]):
            return "Discard requires a card and existing destination deck."
        if kind in {"gain", "set_counter"} and (
                not isinstance(e.get("counter"), str) or not e["counter"]
                or not integer(e.get("amount" if kind == "gain" else "value"))):
            return "Counter effects require a counter name and integer value."
        if kind == "move_piece" and (not isinstance(e.get("piece"), str)
                                     or e.get("to") not in ["chosen", *spaces(r)]
                                     or type(e.get("any", False)) is not bool):
            return "Move requires a piece and qualified destination (or chosen)."
        if kind == "place_piece" and (str(e.get("template")) not in r["pieces"]
                                      or not key(e.get("to"), spaces(r))):
            return "Place requires an existing template and qualified space."
        return None

    for definition in [*card_definitions, *action_definitions]:
        for e in definition["effects"]:
            problem = effect_problem(e)
            if problem:
                problems.append(f"{definition.get('name', definition.get('label'))}: {problem}")
    for action in action_definitions:
        p = action["params"]
        cost = p.get("cost", {})
        if not isinstance(cost, dict) or any(not integer(v, 0) for v in cost.values()):
            problems.append("Action cost must map counter names to nonnegative integers.")
        if not isinstance(p.get("filter", {}), dict):
            problems.append("Action filter must be an attribute object.")
        if type(p.get("any", False)) is not bool:
            problems.append("Action any must be a boolean.")
        if action["kind"] == "draw":
            problem = effect_problem({"type": "draw", "deck": p.get(
                "deck", r["setup"].get("draw_deck")), "count": p.get("count", 1)})
            if problem:
                problems.append(problem)
    for condition in r["win_conditions"]:
        if not isinstance(condition, dict):
            problems.append("Win conditions must be objects.")
            continue
        kind = condition.get("type")
        if kind not in ["counter_at_least", "deck_empty"]:
            problems.append("Unknown win condition.")
        elif not isinstance(condition.get("counter"), str):
            problems.append("Win condition requires a counter name.")
        elif kind == "counter_at_least" and not integer(condition.get("value")):
            problems.append("Counter win threshold must be an integer.")
        elif kind == "deck_empty" and (not key(condition.get("deck"), r["decks"])
                                       or condition.get("winner") != "highest"):
            problems.append("Deck-empty win requires a deck and winner=highest.")
    return problems
