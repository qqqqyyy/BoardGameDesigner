"""Portable design files: validate in memory before Django writes any rows."""
import json
from copy import deepcopy

from django.core.exceptions import ValidationError
from django.db import IntegrityError, models, transaction

from . import models as m
from .attributes import validate_attribute_value
from .engine.validation import validate_ruleset
from .exceptions import GameFileError

FORMAT = "boardgame-designer/1"
FIELDS = {
    m.GameDefinition: "name slug description min_players max_players setup win_conditions",
    m.AttributeDefinition: "applies_to key label type choices default required",
    m.CardTemplate: "name text attributes effects",
    m.DeckDefinition: "key name scope role",
    m.BoardDefinition: "name layout width height",
    m.Space: "key label x y attributes",
    m.PieceTemplate: "name attributes owner_kind count_per_player",
    m.ActionDefinition: "key label kind params effects",
    m.PhaseDefinition: "order name end_condition max_actions",
    m.DeckEntry: "count",
}
SECTIONS = {
    "attributes": (m.AttributeDefinition, "attribute_definitions", ("applies_to", "key")),
    "cards": (m.CardTemplate, "cards", ("name",)),
    "decks": (m.DeckDefinition, "decks", ("key",)),
    "boards": (m.BoardDefinition, "boards", ("name",)),
    "pieces": (m.PieceTemplate, "pieces", ("name",)),
    "actions": (m.ActionDefinition, "actions", ("key",)),
    "phases": (m.PhaseDefinition, "phases", ()),
}
CONTAINERS = {"setup": dict, "win_conditions": list, "attributes": dict,
              "effects": list, "params": dict, "choices": list}


def _values(obj):
    return {key: deepcopy(getattr(obj, key)) for key in FIELDS[type(obj)].split()}


def _translate_effects(effects, cards, pieces, spaces):
    """Translate only reference slots; ordinary designer text remains untouched."""
    result = deepcopy(effects)
    if not isinstance(result, list):
        return result
    for effect in result:
        if not isinstance(effect, dict):
            continue
        kind = effect.get("type")
        if kind == "discard" and effect.get("card") != "self":
            effect["card"] = cards.get(str(effect.get("card")), effect.get("card"))
        if kind == "place_piece":
            effect["template"] = pieces.get(str(effect.get("template")), effect.get("template"))
        if (kind in ("place_piece", "move_piece")
                and isinstance(effect.get("to"), str) and effect["to"] != "chosen"):
            effect["to"] = spaces.get(effect.get("to"), effect.get("to"))
    return result


def export_game(game: m.GameDefinition) -> dict:
    """Copy design rows without IDs, owners, timestamps or play-test sessions.

    Explicit field lists prevent new model fields from silently changing the file
    contract. Primary-key order survives recreation, including phase order ties.
    """
    if not game.pk:
        raise GameFileError(["Save the game before exporting it."])
    data = {"format": FORMAT, **_values(game)}
    for section, (_, relation, _) in SECTIONS.items():
        data[section] = [_values(obj) for obj in getattr(game, relation).order_by("pk")]
    for row, deck in zip(data["decks"], game.decks.order_by("pk"), strict=True):
        row["cards"] = [{"card": entry.card.name, "count": entry.count}
                        for entry in deck.entries.select_related("card").order_by("pk")]
    locations = {}
    for row, board in zip(data["boards"], game.boards.order_by("pk"), strict=True):
        row["spaces"] = [_values(space) for space in board.spaces.order_by("pk")]
        row["links"] = [[link.a.key, link.b.key]
                        for link in board.links.select_related("a", "b").order_by("pk")]
        locations.update({f"{board.pk}:{s['key']}": f"{board.name}:{s['key']}"
                          for s in row["spaces"]})
    for row, phase in zip(data["phases"], game.phases.order_by("pk"), strict=True):
        row["allowed_actions"] = list(phase.allowed_actions.order_by("pk").values_list("key", flat=True))
    cards = {str(c.pk): c.name for c in game.cards.all()}
    pieces = {str(p.pk): p.name for p in game.pieces.all()}
    for row in data["cards"] + data["actions"]:
        row["effects"] = _translate_effects(row["effects"], cards, pieces, locations)
    problems = _validate(data)
    if problems:
        raise GameFileError(problems)
    return data


class _Validator:
    """Reuse Django field validators without save(), FK queries or coercion.

    Django fields normally coerce form strings; a JSON document has explicit
    types, so check those first (especially bool, which subclasses int).
    """

    def __init__(self):
        self.problems = []

    def error(self, path, message):
        self.problems.append(f"{path}: {message}")

    def array(self, row, key, path):
        value = row.get(key)
        if not isinstance(value, list):
            self.error(f"{path}.{key}", "Required JSON list.")
            return []
        return value

    def row(self, value, model, path):
        if not isinstance(value, dict):
            self.error(path, "Expected a JSON object.")
            return None
        # Invalid slots get safe placeholders only for continued validation.
        # Persistence still uses the original document and is blocked by errors.
        cleaned = dict(value)
        for name in FIELDS[model].split():
            field = model._meta.get_field(name)
            if name not in value:
                if model is m.GameDefinition and name == "description":
                    continue
                self.error(f"{path}.{name}", "Required field is missing.")
                cleaned[name] = field.get_default()
                continue
            item = value[name]
            expected = (bool if isinstance(field, models.BooleanField) else
                        int if isinstance(field, models.IntegerField) else
                        str if isinstance(field, (models.CharField, models.TextField)) else
                        CONTAINERS.get(name))
            if item is None and field.null:
                continue
            if expected and type(item) is not expected:
                self.error(f"{path}.{name}", f"Expected {expected.__name__}.")
                cleaned[name] = field.get_default()
                continue
            try:
                field.clean(item, None)
            except ValidationError as exc:
                for message in exc.messages:
                    self.error(f"{path}.{name}", message)
                cleaned[name] = field.get_default()
        return cleaned

    def rows(self, rows, model, unique, path):
        result = []
        seen = set()
        for index, value in enumerate(rows):
            location = f"{path}[{index}]"
            row = self.row(value, model, location)
            if row is None:
                continue
            identity = tuple(row[key] for key in unique)
            if unique and identity in seen:
                self.error(location, f"Duplicate {'/'.join(unique)}: {identity}.")
            seen.add(identity)
            result.append((location, row))
        return result


def _validate(data):
    """Collect structural, model, schema and reference errors entirely in memory."""
    v = _Validator()
    try:
        json.dumps(data, allow_nan=False)
    except (TypeError, ValueError, OverflowError):
        v.error("game", "Values must be valid JSON (no NaN, Infinity or Python objects).")
    root = v.row(data, m.GameDefinition, "game")
    if not isinstance(data, dict):
        return v.problems
    if data.get("format") != FORMAT:
        v.error("format", f"Expected {FORMAT!r}.")
    rows = {section: v.rows(v.array(data, section, "game"), model, unique, section)
            for section, (model, _, unique) in SECTIONS.items()}
    if root and root["slug"] in ("new", "import"):
        v.error("slug", "This slug is reserved for the game creation/import pages.")
    if root and root["min_players"] > root["max_players"]:
        v.error("max_players", "Must be at least min_players.")
    definitions = []
    for path, row in rows["attributes"]:
        definition = m.AttributeDefinition(**{k: row[k] for k in FIELDS[m.AttributeDefinition].split()})
        try:
            definition.clean()
        except ValidationError as exc:
            for message in exc.messages:
                v.error(path, message)
        definitions.append(definition)
    boards = {}
    for path, board in rows["boards"]:
        spaces = v.rows(v.array(board, "spaces", path), m.Space, ("key",), f"{path}.spaces")
        boards[board["name"]] = {**board, "spaces": {s["key"]: s for _, s in spaces}}
        for index, link in enumerate(v.array(board, "links", path)):
            if (not isinstance(link, list) or len(link) != 2
                    or any(not isinstance(k, str) or k not in boards[board["name"]]["spaces"]
                           for k in link)):
                v.error(f"{path}.links[{index}]", "Expected two existing space keys on this board.")
        _attributes(v, spaces, "space", definitions)
    for section, scope in (("cards", "card"), ("pieces", "piece")):
        _attributes(v, rows[section], scope, definitions)
    cards = {r["name"]: r for _, r in rows["cards"]}
    decks = {r["key"]: r for _, r in rows["decks"]}
    actions = {r["key"]: r for _, r in rows["actions"]}
    for path, deck in rows["decks"]:
        seen = set()
        for index, entry in enumerate(v.array(deck, "cards", path)):
            location = f"{path}.cards[{index}]"
            if not isinstance(entry, dict):
                v.error(location, "Expected a JSON object.")
                continue
            v.row(entry, m.DeckEntry, location)
            name = entry.get("card")
            if not isinstance(name, str) or name not in cards:
                v.error(location, "card must name an existing card.")
            elif name in seen:
                v.error(location, f"Duplicate card entry: {name}.")
            else:
                seen.add(name)
    for path, phase in rows["phases"]:
        if phase["end_condition"] == "after_actions" and not phase["max_actions"]:
            v.error(path, "max_actions is required for after_actions.")
        seen = set()
        for key in v.array(phase, "allowed_actions", path):
            if not isinstance(key, str) or key not in actions:
                v.error(path, "allowed_actions must reference existing action keys.")
            elif key in seen:
                v.error(path, f"Duplicate allowed action: {key}.")
            else:
                seen.add(key)
    setup = data.get("setup") if isinstance(data.get("setup"), dict) else {}
    hand = setup.get("hand_size", 0)
    if type(hand) is not int or hand < 0:
        v.error("setup.hand_size", "Must be a nonnegative integer.")
    draw = setup.get("draw_deck")
    if draw is not None and (not isinstance(draw, str) or draw not in decks):
        v.error("setup.draw_deck", "Must reference an existing deck.")
    elif hand and not draw:
        v.error("setup.hand_size", "Requires a draw_deck.")
    counters = setup.get("counters", {})
    if not isinstance(counters, dict) or any(type(n) is not int for n in counters.values()):
        v.error("setup.counters", "Must be an object of integers.")
    rules = {"cards": cards, "actions": actions, "decks": decks, "boards": boards,
             "pieces": {r["name"]: r for _, r in rows["pieces"]}, "setup": setup,
             "win_conditions": data.get("win_conditions", [])
             if isinstance(data.get("win_conditions"), list) else []}
    v.problems.extend(validate_ruleset(
        rules,
        card_definitions=[row for _, row in rows["cards"]],
        action_definitions=[row for _, row in rows["actions"]],
    ))
    return v.problems


def _attributes(v, rows, scope, definitions):
    schema = {d.key: d for d in definitions if d.applies_to == scope}
    for path, row in rows:
        values = row["attributes"]
        for key in values.keys() - schema.keys():
            v.error(path, f"Unknown attribute: {key}.")
        for key, definition in schema.items():
            value = values.get(key, definition.default)
            if key not in values and value is None:
                if definition.required:
                    v.error(path, f"{key}: required attribute is missing.")
                continue
            try:
                validate_attribute_value(definition, value)
            except ValidationError as exc:
                for message in exc.messages:
                    v.error(path, message)


def _create(model, row, **parents):
    """Only allowlisted fields reach the ORM; input cannot set IDs or ownership."""
    return model.objects.create(**{key: deepcopy(row[key]) for key in FIELDS[model].split()
                                   if key in row}, **parents)


def import_game(data: dict, *, replace: bool = False) -> m.GameDefinition:
    """Validate before writes; atomic replacement also rolls back cascaded sessions.

    An outer integrity-error handler runs after the atomic block has rolled back,
    so a concurrent unique-slug collision becomes a usable domain exception.
    Copying and validation can recurse more deeply than JSON parsing; convert
    those failures before entering the transaction or deleting an existing game.
    """
    try:
        data = deepcopy(data)
        problems = _validate(data)
    except RecursionError as exc:
        raise GameFileError(["game: JSON nesting is too deep; simplify nested values."]) from exc
    slug = data.get("slug") if isinstance(data, dict) else None
    if isinstance(slug, str) and not replace and m.GameDefinition.objects.filter(slug=slug).exists():
        problems.append(f"slug: A game with slug '{slug}' already exists; use replace=True.")
    if problems:
        raise GameFileError(problems)
    try:
        with transaction.atomic():
            existing = m.GameDefinition.objects.select_for_update().filter(slug=data["slug"])
            if existing.exists():
                if not replace:
                    raise GameFileError([f"slug: A game with slug '{data['slug']}' already exists."])
                existing.delete()
            return _persist(data)
    except IntegrityError as exc:
        raise GameFileError(["The game could not be imported due to a database conflict."]) from exc


def _persist(data):
    game = _create(m.GameDefinition, data)
    for row in data["attributes"]:
        _create(m.AttributeDefinition, row, game=game)
    pieces = {row["name"]: _create(m.PieceTemplate, row, game=game) for row in data["pieces"]}
    locations = {}
    for row in data["boards"]:
        board = _create(m.BoardDefinition, row, game=game)
        spaces = {s["key"]: _create(m.Space, s, board=board) for s in row["spaces"]}
        for a, b in row["links"]:
            m.SpaceLink.objects.create(board=board, a=spaces[a], b=spaces[b])
        locations.update({f"{board.name}:{key}": f"{board.pk}:{key}" for key in spaces})
    cards = {row["name"]: _create(m.CardTemplate, row, game=game) for row in data["cards"]}
    card_ids = {name: str(card.pk) for name, card in cards.items()}
    piece_ids = {name: str(piece.pk) for name, piece in pieces.items()}
    for card in cards.values():
        card.effects = _translate_effects(card.effects, card_ids, piece_ids, locations)
        card.save(update_fields=["effects"])
    for row in data["decks"]:
        deck = _create(m.DeckDefinition, row, game=game)
        for entry in row["cards"]:
            _create(m.DeckEntry, entry, deck=deck, card=cards[entry["card"]])
    actions = {}
    for row in data["actions"]:
        row = {**row, "effects": _translate_effects(row["effects"], card_ids, piece_ids, locations)}
        actions[row["key"]] = _create(m.ActionDefinition, row, game=game)
    for row in data["phases"]:
        phase = _create(m.PhaseDefinition, row, game=game)
        phase.allowed_actions.set([actions[key] for key in row["allowed_actions"]])
    return game
