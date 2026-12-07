"""Design data: related_name gives forms and services stable reverse query APIs."""
from typing import ClassVar

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models

from .attributes import validate_attribute_value, validate_attributes


def options(*values):
    return [(value, value.replace("_", " ").title()) for value in values]


def require_json(value, expected, field):
    """JSONField accepts scalars too; domain fields require specific containers."""
    if not isinstance(value, expected):
        raise ValidationError({field: f"Must be a JSON {expected.__name__}."})


class DesignModel(models.Model):
    """Abstract timestamps add columns to children without an extra parent table."""
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True

    def __str__(self):
        return str(getattr(self, "name", None) or getattr(self, "label", None)
                   or getattr(self, "key", None) or f"{self._meta.verbose_name} {self.pk}")


class GameDefinition(DesignModel):
    name = models.CharField(max_length=200)
    slug = models.SlugField(unique=True)
    description = models.TextField(blank=True)
    min_players = models.PositiveIntegerField(default=2, validators=[MinValueValidator(1)])
    max_players = models.PositiveIntegerField(default=4, validators=[MinValueValidator(1)])
    setup = models.JSONField(default=dict, blank=True)
    win_conditions = models.JSONField(default=list, blank=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                              on_delete=models.SET_NULL, related_name="game_definitions")

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(condition=models.Q(min_players__gte=1), name="game_min_positive"),
            models.CheckConstraint(condition=models.Q(max_players__gte=models.F("min_players")),
                                   name="game_player_range"),
        ]

    def clean(self):
        super().clean()
        if (self.min_players is not None and self.max_players is not None
                and self.min_players > self.max_players):
            raise ValidationError({"max_players": "Must be at least min players."})
        require_json(self.setup, dict, "setup")
        require_json(self.win_conditions, list, "win_conditions")


class AttributeDefinition(DesignModel):
    game = models.ForeignKey(GameDefinition, on_delete=models.CASCADE,
                             related_name="attribute_definitions")
    applies_to = models.CharField(max_length=10, choices=options("card", "piece", "space", "player"))
    key = models.SlugField()
    label = models.CharField(max_length=200)
    type = models.CharField(max_length=10, choices=options("int", "text", "bool", "choice"))
    choices = models.JSONField(default=list, blank=True)
    default = models.JSONField(default=None, null=True, blank=True)
    required = models.BooleanField(default=False)

    class Meta:
        constraints: ClassVar = [models.UniqueConstraint(fields=["game", "applies_to", "key"],
                                               name="unique_attribute_key")]

    def clean(self):
        super().clean()
        require_json(self.choices, list, "choices")
        if self.type == "choice" and (not self.choices or
                                      any(type(v) is not str for v in self.choices)):
            raise ValidationError({"choices": "Provide a nonempty list of text choices."})
        if self.default is not None:
            try:
                validate_attribute_value(self, self.default)
            except ValidationError as exc:
                raise ValidationError({"default": exc.messages}) from exc


class AttributedModel(DesignModel):
    """ModelForm invokes clean(); services must use full_clean() before save()."""
    attributes = models.JSONField(default=dict, blank=True)

    class Meta:
        abstract = True

    def clean(self):
        super().clean()
        game = self.board.game if isinstance(self, Space) and self.board_id else (
            self.game if getattr(self, "game_id", None) else None)
        if game is not None:
            try:
                self.attributes = validate_attributes(game, self.attribute_scope, self.attributes)
            except ValidationError as exc:
                raise ValidationError({"attributes": exc.messages}) from exc


class CardTemplate(AttributedModel):
    attribute_scope = "card"
    game = models.ForeignKey(GameDefinition, on_delete=models.CASCADE, related_name="cards")
    name = models.CharField(max_length=200)
    text = models.TextField(blank=True)
    effects = models.JSONField(default=list, blank=True)

    def clean(self):
        super().clean()
        require_json(self.effects, list, "effects")


class DeckDefinition(DesignModel):
    game = models.ForeignKey(GameDefinition, on_delete=models.CASCADE, related_name="decks")
    key = models.SlugField()
    name = models.CharField(max_length=200)
    scope = models.CharField(max_length=12, default="shared", choices=options("shared", "per_player"))
    role = models.CharField(max_length=10, default="draw",
                            choices=options("draw", "discard", "market", "other"))

    class Meta:
        constraints: ClassVar = [models.UniqueConstraint(fields=["game", "key"], name="unique_deck_key")]


class DeckEntry(DesignModel):
    deck = models.ForeignKey(DeckDefinition, on_delete=models.CASCADE, related_name="entries")
    card = models.ForeignKey(CardTemplate, on_delete=models.CASCADE, related_name="deck_entries")
    count = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1)])

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["deck", "card"], name="unique_deck_card"),
            models.CheckConstraint(condition=models.Q(count__gte=1), name="deck_count_positive"),
        ]

    def clean(self):
        super().clean()
        if self.deck_id and self.card_id and self.deck.game_id != self.card.game_id:
            raise ValidationError({"card": "Card must belong to the deck's game."})

    def __str__(self):
        return f"{self.count} x {self.card}"


class BoardDefinition(DesignModel):
    game = models.ForeignKey(GameDefinition, on_delete=models.CASCADE, related_name="boards")
    name = models.CharField(max_length=200)
    layout = models.CharField(max_length=10, default="grid", choices=options("grid", "hex", "graph"))
    width = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1)])
    height = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1)])

    class Meta:
        constraints: ClassVar = [models.CheckConstraint(
            condition=models.Q(width__gte=1, height__gte=1), name="board_dimensions_positive")]


class Space(AttributedModel):
    attribute_scope = "space"
    board = models.ForeignKey(BoardDefinition, on_delete=models.CASCADE, related_name="spaces")
    key = models.SlugField()
    label = models.CharField(max_length=200, blank=True)
    x = models.IntegerField(default=0)
    y = models.IntegerField(default=0)

    class Meta:
        constraints: ClassVar = [models.UniqueConstraint(fields=["board", "key"], name="unique_space_key")]


class SpaceLink(DesignModel):
    board = models.ForeignKey(BoardDefinition, on_delete=models.CASCADE, related_name="links")
    a = models.ForeignKey(Space, on_delete=models.CASCADE, related_name="outgoing_links")
    b = models.ForeignKey(Space, on_delete=models.CASCADE, related_name="incoming_links")

    def clean(self):
        super().clean()
        for field in ("a", "b"):
            if getattr(self, f"{field}_id") and getattr(self, field).board_id != self.board_id:
                raise ValidationError({field: "Space must belong to this board."})

    def __str__(self):
        return f"{self.a} -> {self.b}"


class PieceTemplate(AttributedModel):
    attribute_scope = "piece"
    game = models.ForeignKey(GameDefinition, on_delete=models.CASCADE, related_name="pieces")
    name = models.CharField(max_length=200)
    owner_kind = models.CharField(max_length=10, default="player", choices=options("player", "neutral"))
    count_per_player = models.PositiveIntegerField(default=1)


class ActionDefinition(DesignModel):
    game = models.ForeignKey(GameDefinition, on_delete=models.CASCADE, related_name="actions")
    key = models.SlugField()
    label = models.CharField(max_length=200)
    kind = models.CharField(max_length=12,
                           choices=options("play_card", "move_piece", "draw", "pass", "custom"))
    params = models.JSONField(default=dict, blank=True)
    effects = models.JSONField(default=list, blank=True)

    class Meta:
        constraints: ClassVar = [models.UniqueConstraint(fields=["game", "key"], name="unique_action_key")]

    def clean(self):
        super().clean()
        require_json(self.params, dict, "params")
        require_json(self.effects, list, "effects")


class PhaseDefinition(DesignModel):
    game = models.ForeignKey(GameDefinition, on_delete=models.CASCADE, related_name="phases")
    order = models.PositiveIntegerField(default=0)
    name = models.CharField(max_length=200)
    allowed_actions = models.ManyToManyField(ActionDefinition, blank=True, related_name="phases")
    end_condition = models.CharField(max_length=15, default="on_pass",
                                    choices=options("on_pass", "after_actions"))
    max_actions = models.PositiveIntegerField(null=True, blank=True, validators=[MinValueValidator(1)])

    class Meta:
        ordering: ClassVar = ["order", "pk"]
        constraints: ClassVar = [models.CheckConstraint(condition=(models.Q(max_actions__isnull=True) |
                       models.Q(max_actions__gte=1)), name="phase_max_positive")]

    def clean(self):
        super().clean()
        if self.end_condition == "after_actions" and not self.max_actions:
            raise ValidationError({"max_actions": "Required when ending after actions."})


class GameSession(DesignModel):
    """Frozen JSON rules isolate a play-test from subsequent editor changes."""
    definition = models.ForeignKey(GameDefinition, on_delete=models.PROTECT,
                                   related_name="sessions")
    ruleset = models.JSONField()
    state = models.JSONField()
    version = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=10, default="active", choices=options("active", "finished"))
    seed = models.BigIntegerField()
    winner_seat = models.PositiveIntegerField(null=True, blank=True)


class Seat(DesignModel):
    """Stable indices address players inside the JSON engine state."""
    session = models.ForeignKey(GameSession, on_delete=models.CASCADE, related_name="seats")
    index = models.PositiveIntegerField()
    name = models.CharField(max_length=200)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                             null=True, blank=True, related_name="game_seats")

    class Meta:
        ordering: ClassVar = ["index"]
        constraints: ClassVar = [models.UniqueConstraint(fields=["session", "index"],
                                                         name="unique_session_seat")]


class GameEvent(models.Model):
    """Services append one row per accepted command in the state transaction."""
    session = models.ForeignKey(GameSession, on_delete=models.CASCADE, related_name="events")
    seq = models.PositiveIntegerField()
    seat_index = models.PositiveIntegerField(null=True, blank=True)
    action = models.JSONField()
    events = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering: ClassVar = ["seq"]
        constraints: ClassVar = [models.UniqueConstraint(fields=["session", "seq"],
                                                         name="unique_session_event")]

    def __str__(self):
        return f"Session {self.session_id}, event {self.seq}"

