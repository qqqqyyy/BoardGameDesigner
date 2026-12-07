"""HTTP-independent design API; frontend writes enter through this module."""
import json
import secrets
from copy import deepcopy

from django.core.exceptions import ValidationError
from django.db import OperationalError, router, transaction
from django.db.models.deletion import Collector

from . import models
from .engine import Action, GameState, apply_action, legal_actions, new_game
from .engine.validation import validate_ruleset
from .exceptions import InvalidGame, SessionNotFound, StaleSession
from .gamefile import export_game, import_game  # noqa: F401 -- public service API

DESIGN_MODELS = (
    models.GameDefinition, models.AttributeDefinition, models.CardTemplate,
    models.DeckDefinition, models.DeckEntry, models.BoardDefinition, models.Space,
    models.SpaceLink, models.PieceTemplate, models.ActionDefinition, models.PhaseDefinition,
)

# Stable UI keys also include Django's automatically created M2M join model.
GAME_DELETION_MODELS = {
    "games": models.GameDefinition,
    "attributes": models.AttributeDefinition,
    "cards": models.CardTemplate,
    "decks": models.DeckDefinition,
    "deck_entries": models.DeckEntry,
    "boards": models.BoardDefinition,
    "spaces": models.Space,
    "space_links": models.SpaceLink,
    "pieces": models.PieceTemplate,
    "actions": models.ActionDefinition,
    "phases": models.PhaseDefinition,
    "allowed_actions": models.PhaseDefinition.allowed_actions.through,
    "sessions": models.GameSession,
    "seats": models.Seat,
    "events": models.GameEvent,
}


def _game_deletion_collector(game):
    """Use Django's cascade graph for previews, including optimized bulk deletes.

    Collecting is read-only: Collector.delete() is the separate write operation.
    Querying the root afresh avoids counting an already-deleted model instance.
    """
    if not isinstance(game, models.GameDefinition) or game.pk is None:
        raise InvalidGame("Provide a saved game to delete.")
    using = router.db_for_write(models.GameDefinition, instance=game)
    collector = Collector(using=using)
    collector.collect(models.GameDefinition.objects.using(using).filter(pk=game.pk))
    return collector


def game_deletion_counts(game: models.GameDefinition) -> dict:
    """Return row counts without writing, for a deletion confirmation page.

    Every key is present, including zeros. Deck entries count rows, not physical
    card copies. The preview is current data, not a reservation: a later delete
    recollects the graph so its returned counts describe what was actually removed.
    """
    collector = _game_deletion_collector(game)
    rows_by_model = {model._meta.label: {row.pk for row in rows}
                     for model, rows in collector.data.items()}
    # A join row can be reached from both parents. Django deletes it once, so
    # deduplicate primary keys across fast-delete querysets for the preview too.
    for queryset in collector.fast_deletes:
        label = queryset.model._meta.label
        rows_by_model.setdefault(label, set()).update(queryset.values_list("pk", flat=True))
    return _deletion_counts({label: len(rows) for label, rows in rows_by_model.items()})


def _deletion_counts(counts):
    return {key: counts.get(model._meta.label, 0)
            for key, model in GAME_DELETION_MODELS.items()}


def delete_game(game: models.GameDefinition) -> dict:
    """Atomically cascade a game, its design and all active/finished play-tests.

    Django's deletion result reports actual deleted rows per model, so concurrent
    edits since the confirmation preview do not produce stale reported counts.
    User accounts are referenced parents, not owned children, and remain intact.
    """
    using = router.db_for_write(models.GameDefinition, instance=game)
    with transaction.atomic(using=using):
        collector = _game_deletion_collector(game)
        _, counts = collector.delete()
    return _deletion_counts(counts)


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
    if not problems:
        problems.extend(validate_ruleset(compile_ruleset(game)))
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


@transaction.atomic
def start_session(game, seat_names, seed=None):
    """Freeze a validated design and create seats together, or roll back both."""
    problems = validate_game(game)
    if problems:
        raise InvalidGame("\n".join(problems))
    if (not isinstance(seat_names, list) or not game.min_players <= len(seat_names) <= game.max_players
            or any(not isinstance(n, str) or not n.strip() or len(n.strip()) > 200
                   for n in seat_names)):
        raise InvalidGame("Provide a nonempty name per seat within the game's player limits.")
    seed = secrets.randbits(63) if seed is None else seed
    if type(seed) is not int or not -(2**63) <= seed < 2**63:
        raise InvalidGame("Seed must be a signed 64-bit integer.")
    names = [n.strip() for n in seat_names]
    ruleset = compile_ruleset(game)
    state = new_game(ruleset, names, seed)
    session = models.GameSession.objects.create(definition=game, ruleset=ruleset,
                                                state=state.to_dict(), seed=seed)
    models.Seat.objects.bulk_create([models.Seat(session=session, index=i, name=name)
                                    for i, name in enumerate(names)])
    return session


def legal_actions_for(session):
    """Return stable serialized button IDs; only the action dict is submitted."""
    result = []
    for action in legal_actions(session.ruleset, GameState.from_dict(session.state)):
        label = session.ruleset["actions"][action.key]["label"]
        if "card" in action.params:
            label += ": " + session.ruleset["cards"][action.params["card"]]["name"]
        if "piece" in action.params:
            label += f": {action.params['piece']} → {action.params['to']}"
        data = action.to_dict()
        result.append({"id": json.dumps(data, sort_keys=True, separators=(",", ":")),
                       "label": label, "action": data})
    return result


def submit_action(session_id, action, expected_version):
    """Expose a domain retry error when concurrent SQLite writers contend."""
    try:
        return _submit_action(session_id, action, expected_version)
    except OperationalError as exc:
        if "locked" in str(exc).lower():
            raise StaleSession("The table is busy. Reload and try again.") from exc
        raise


@transaction.atomic
def _submit_action(session_id, action, expected_version):
    """Lock before reading and reject stale forms before changing any state.

    PostgreSQL locks the row; the conditional UPDATE additionally enforces the
    version comparison on SQLite, where SELECT FOR UPDATE is a no-op. State,
    version and append-only event are committed in the same transaction.
    """
    try:
        session = models.GameSession.objects.select_for_update().get(pk=session_id)
    except models.GameSession.DoesNotExist as exc:
        raise SessionNotFound("Session not found.") from exc
    if type(expected_version) is not int or session.version != expected_version:
        raise StaleSession("This table changed. Review the current state and try again.")
    command = Action.from_dict(action)
    state, events = apply_action(session.ruleset, GameState.from_dict(session.state), command)
    from django.utils import timezone

    changed = models.GameSession.objects.filter(pk=session.pk, version=expected_version).update(
        state=state.to_dict(), version=expected_version + 1,
        status="finished" if state.finished else "active", winner_seat=state.winner,
        updated_at=timezone.now())
    if not changed:
        raise StaleSession("This table changed. Review the current state and try again.")
    models.GameEvent.objects.create(session=session, seq=expected_version + 1,
                                   seat_index=command.seat_index, action=command.to_dict(),
                                   events=events)
    session.refresh_from_db()
    return session


def session_view(session, seat_index=None):
    """Project frozen rules into template data without exposing opponents' cards.

    Omitted seat means the active seat for local hot-seat play. Logs deliberately
    omit raw action/effect payloads, which can contain another player's cards.
    """
    state = GameState.from_dict(session.state)
    seat_index = state.active_seat if seat_index is None else seat_index
    if type(seat_index) is not int or not 0 <= seat_index < len(state.players):
        raise InvalidGame("Unknown seat.")
    players = []
    for i, player in enumerate(state.players):
        players.append({"index": i, "name": player.name, "counters": player.counters,
                        "hand_count": len(player.hand), "active": i == state.active_seat})
    hand = [{**deepcopy(session.ruleset["cards"][card]), "id": card}
            for card in state.players[seat_index].hand]
    boards = []
    for bid, board in session.ruleset.get("boards", {}).items():
        cells = []
        for key, space in board["spaces"].items():
            location = f"{bid}:{key}"
            cells.append({**deepcopy(space), "location": location,
                          "pieces": [{"id": pid, **piece} for pid, piece in state.pieces.items()
                                     if piece["space"] == location]})
        boards.append({**deepcopy(board), "id": bid, "cells": cells})
    log = [{"seq": event.seq, "seat_index": event.seat_index,
            "label": session.ruleset["actions"][event.action["key"]]["label"],
            "created_at": event.created_at} for event in session.events.order_by("-seq")[:20]]
    return {"session_id": session.pk, "name": session.ruleset["name"], "version": session.version,
            "status": session.status, "turn": state.turn, "active_seat": state.active_seat,
            "seat_index": seat_index, "phase": session.ruleset["phases"][state.phase_index],
            "players": players, "hand": hand, "boards": boards, "pieces": state.pieces,
            "decks": [{"key": k, "count": len(v)} for k, v in state.decks.items()],
            "finished": state.finished, "winner": state.winner,
            "legal_actions": legal_actions_for(session) if seat_index == state.active_seat else [],
            "recent_log": log}
