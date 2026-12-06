"""HTTP-independent design API; frontend writes enter through this module."""
from copy import deepcopy

from django.core.exceptions import ValidationError
from django.db import transaction

from . import models

DESIGN_MODELS = (
    models.GameDefinition, models.AttributeDefinition, models.CardTemplate,
    models.DeckDefinition, models.DeckEntry, models.BoardDefinition, models.Space,
    models.SpaceLink, models.PieceTemplate, models.ActionDefinition, models.PhaseDefinition,
)


@transaction.atomic
def save_design(instance, *, allowed_actions=None):
    """Validate and save a ModelForm's commit=False instance atomically.

    For phases pass the form's cleaned allowed_actions explicitly: Django cannot
    validate an M2M in model.clean() before the instance has a primary key.
    The caller selects permitted form fields and assigns the parent from the URL.
    """
    if type(instance) not in DESIGN_MODELS:
        raise TypeError("Expected a design model.")
    if allowed_actions is not None and not isinstance(instance, models.PhaseDefinition):
        raise ValidationError("Only phases have allowed actions.")
    actions = None if allowed_actions is None else list(allowed_actions)
    if actions is not None and any(a.game_id != instance.game_id for a in actions):
        raise ValidationError({"allowed_actions": "Actions must belong to the phase's game."})
    instance.full_clean()
    instance.save()
    if actions is not None:
        instance.allowed_actions.set(actions)
    return instance


@transaction.atomic
def delete_design(instance):
    """Keep editor deletes behind the domain API; Django cascades owned children."""
    if type(instance) not in DESIGN_MODELS:
        raise TypeError("Expected a design model.")
    instance.delete()


def _design_objects(game):
    yield game
    for relation in ("attribute_definitions", "cards", "decks", "boards", "pieces", "actions",
                     "phases"):
        for obj in getattr(game, relation).all():
            yield obj
            if isinstance(obj, models.DeckDefinition):
                yield from obj.entries.all()
            if isinstance(obj, models.BoardDefinition):
                yield from obj.spaces.all()
                yield from obj.links.all()


def validate_game(game):
    """Collect editor-friendly problems without saving normalized model values.

    Rechecking all children catches schemas changed after cards were authored and
    invalid rows created outside the service (save() alone does not call clean()).
    """
    problems = []
    if not game.pk:
        return ["Save the game before validating its design."]
    for obj in _design_objects(game):
        try:
            obj.full_clean()
        except ValidationError as exc:
            problems.extend(f"{obj._meta.verbose_name} {obj}: {message}" for message in exc.messages)
    phases = list(game.phases.prefetch_related("allowed_actions"))
    if not phases:
        problems.append("Game has no phases.")
    for phase in phases:
        actions = list(phase.allowed_actions.all())
        if not actions:
            problems.append(f"Phase {phase.name} has no actions.")
        if any(action.game_id != game.pk for action in actions):
            problems.append(f"Phase {phase.name} references actions from another game.")
    if isinstance(game.setup, dict):
        deck = game.setup.get("draw_deck")
        if deck is not None and not game.decks.filter(key=str(deck)).exists():
            problems.append(f"Setup references missing draw deck '{deck}'.")
        hand_size = game.setup.get("hand_size", 0)
        if type(hand_size) is not int or hand_size < 0:
            problems.append("Setup hand_size must be a nonnegative integer.")
        elif hand_size and not deck:
            problems.append("Setup hand_size requires a draw_deck.")
        counters = game.setup.get("counters", {})
        if not isinstance(counters, dict) or any(type(v) is not int for v in counters.values()):
            problems.append("Setup counters must be an object of integers.")
    return problems


def _row(obj, *fields):
    return {"id": obj.pk, **{field: deepcopy(getattr(obj, field)) for field in fields}}


def compile_ruleset(game):
    """Copy the complete design into JSON primitives, detached from ORM objects.

    Keys for card/piece/board maps are strings so JSON round-tripping preserves
    equality. Decks/actions use designer keys; phases retain explicit order.
    Compilation supports incomplete drafts with valid attributes; validate_game
    is the play gate. Invalid attributes raise Django ValidationError.
    """
    if not game.pk:
        raise ValidationError("Save the game before compiling its design.")
    result = _row(game, "name", "slug", "description", "min_players", "max_players",
                  "setup", "win_conditions", "owner_id")
    result["attributes"] = [_row(d, "applies_to", "key", "label", "type", "choices", "default",
                                  "required") for d in game.attribute_definitions.order_by("pk")]
    for relation, fields in (
        ("cards", ("name", "text", "attributes", "effects")),
        ("pieces", ("name", "attributes", "owner_kind", "count_per_player")),
    ):
        result[relation] = {}
        for obj in getattr(game, relation).order_by("pk"):
            obj.clean()
            result[relation][str(obj.pk)] = _row(obj, *fields)
    result["decks"] = {}
    for deck in game.decks.prefetch_related("entries").order_by("pk"):
        result["decks"][deck.key] = {
            **_row(deck, "key", "name", "scope", "role"),
            "entries": [{"card": str(e.card_id), "count": e.count}
                        for e in deck.entries.order_by("pk")],
        }
    result["boards"] = {}
    for board in game.boards.order_by("pk"):
        spaces = {}
        for space in board.spaces.order_by("pk"):
            space.clean()
            spaces[space.key] = _row(space, "key", "label", "x", "y", "attributes")
        result["boards"][str(board.pk)] = {
            **_row(board, "name", "layout", "width", "height"), "spaces": spaces,
            "links": [{"a": link.a.key, "b": link.b.key}
                      for link in board.links.select_related("a", "b").order_by("pk")],
        }
    result["actions"] = {a.key: _row(a, "key", "label", "kind", "params", "effects")
                         for a in game.actions.order_by("pk")}
    result["phases"] = [
        {**_row(p, "order", "name", "end_condition", "max_actions"),
         "allowed_actions": list(p.allowed_actions.order_by("pk").values_list("key", flat=True))}
        for p in game.phases.all()
    ]
    return result
