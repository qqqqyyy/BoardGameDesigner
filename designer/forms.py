"""Explicit ModelForms validate input; only domain services persist their instances."""
import json
from typing import ClassVar

from django import forms
from django.core.exceptions import NON_FIELD_ERRORS, ValidationError

from games import models
from games.attributes import validate_attributes


class GameImportForm(forms.Form):
    """Validate the upload envelope; domain services validate and save the design.

    A plain Form fits a file command better than a ModelForm: one upload creates
    many related models, and request.FILES supplies the multipart file separately.
    """

    file = forms.FileField(
        label="Game JSON file", widget=forms.ClearableFileInput(attrs={"accept": ".json"}))
    replace = forms.BooleanField(
        required=False, label="Replace existing game",
        help_text="Replace the game with the same slug, including deleting its play-test sessions.")

    def clean_file(self):
        """Convert bytes to JSON before handing an HTTP-independent value to services."""
        upload = self.cleaned_data["file"]
        try:
            return json.loads(upload.read().decode("utf-8-sig"))
        except (UnicodeDecodeError, ValueError, RecursionError) as exc:
            raise ValidationError("Upload a valid UTF-8 JSON game file.") from exc


class PlaytestForm(forms.Form):
    """A plain Form validates commands; session creation belongs to the service."""

    seat_names = forms.CharField(widget=forms.Textarea(attrs={"rows": 4}),
                                 help_text="Enter one seat name per line, in turn order.")
    seed = forms.IntegerField(required=False, min_value=-(2**63), max_value=2**63 - 1,
                              help_text="Optional: reuse a seed to reproduce the initial deal.")

    def __init__(self, *args, game, **kwargs):
        super().__init__(*args, **kwargs)
        self.game = game

    def clean_seat_names(self):
        names = [name.strip() for name in self.cleaned_data["seat_names"].splitlines()]
        if any(not name or len(name) > 200 for name in names):
            raise ValidationError("Each name must contain 1 to 200 characters.")
        if not self.game.min_players <= len(names) <= self.game.max_players:
            raise ValidationError(
                f"Enter {self.game.min_players} to {self.game.max_players} seat names.")
        return names


class SessionActionForm(forms.Form):
    """Parse JSON and version before passing an untrusted command to the engine."""

    action = forms.JSONField()
    expected_version = forms.IntegerField(min_value=0)

    def clean_action(self):
        action = self.cleaned_data["action"]
        if not isinstance(action, dict):
            raise ValidationError("Action must be a JSON object.")
        return action


class DesignForm(forms.ModelForm):
    """Bind related choices to URL context, never to a client-supplied game ID."""

    def __init__(self, *args, game=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.game = game
        for field in self.fields.values():
            if isinstance(field, forms.JSONField):
                field.widget = forms.Textarea(attrs={"rows": 3})
        if "card" in self.fields:
            self.fields["card"].queryset = game.cards.all()
        if "allowed_actions" in self.fields:
            self.fields["allowed_actions"].queryset = game.actions.all()
            self.fields["allowed_actions"].widget = forms.CheckboxSelectMultiple(
                choices=self.fields["allowed_actions"].choices)
        for key in ("a", "b"):
            if key in self.fields:
                self.fields[key].queryset = self.instance.board.spaces.all()

    def _update_errors(self, errors):
        """Model.clean may report a field omitted by this particular editor tab."""
        if hasattr(errors, "error_dict"):
            mapped = {}
            for key, messages in errors.error_dict.items():
                mapped.setdefault(key if key in self.fields else NON_FIELD_ERRORS, []).extend(messages)
            errors = ValidationError(mapped)
        super()._update_errors(errors)


class AttributeValuesForm(DesignForm):
    """Generate typed fields from the schema before ModelForm calls model.clean."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.definitions = list(self.game.attribute_definitions.filter(
            applies_to=self.instance.attribute_scope))
        self.fields["attributes"].widget = forms.HiddenInput()
        for definition in self.definitions:
            repair_hint = ""
            options = {"label": definition.label, "required": False,
                       "initial": self.instance.attributes.get(definition.key, definition.default)}
            if definition.type == "int":
                field = forms.IntegerField(**options)
            elif definition.type == "bool":
                field = forms.TypedChoiceField(
                    choices=[("", "Use default / unset"), ("true", "True"), ("false", "False")],
                    coerce=lambda value: value == "true", empty_value=None, **options)
                # Schema edits do not migrate stored JSON. Use strict identities:
                # integers 0/1 compare equal to booleans but are invalid schema values.
                value = options["initial"]
                field.initial = "true" if value is True else "false" if value is False else ""
                if value is not None and type(value) is not bool:
                    repair_hint = (
                        " Stored value is incompatible with this boolean attribute."
                        " Choose True or False, or use default / unset."
                    )
            elif definition.type == "choice":
                field = forms.ChoiceField(choices=[("", "Use default / unset")] +
                                          [(v, v) for v in definition.choices], **options)
            else:
                field = forms.CharField(**options)
            field.help_text = "Required by schema." if definition.required else "Optional."
            field.help_text += repair_hint
            self.fields[f"attr_{definition.key}"] = field

    def clean_attributes(self):
        """Ignore raw JSON input: schema fields are the editable source of truth."""
        return {}

    def clean(self):
        cleaned = super().clean()
        values = {}
        for definition in self.definitions:
            value = cleaned.get(f"attr_{definition.key}")
            if value is not None and value != "":
                values[definition.key] = value
        try:
            cleaned["attributes"] = validate_attributes(
                self.game, self.instance.attribute_scope, values)
        except ValidationError as exc:
            self.add_error(None, exc)
        return cleaned


class GameForm(DesignForm):
    def clean_slug(self):
        """Reserve static routes before ModelForm can save an unreachable game."""
        slug = self.cleaned_data["slug"]
        if slug in {"new", "import"}:
            raise ValidationError(
                "This slug is reserved for creating or importing games. Choose another slug.",
                code="reserved",
            )
        return slug

    class Meta:
        model = models.GameDefinition
        fields: ClassVar = ["name", "slug", "description", "min_players", "max_players"]


class SetupForm(DesignForm):
    class Meta:
        model = models.GameDefinition
        fields: ClassVar = ["setup", "win_conditions"]
        help_texts: ClassVar = {
            "setup": 'JSON, e.g. {"hand_size": 5, "draw_deck": "main", "counters": {"vp": 0}}',
            "win_conditions": 'JSON list, e.g. [{"type": "counter_at_least", '
                              '"counter": "vp", "value": 10}]',
        }


class AttributeForm(DesignForm):
    class Meta:
        model = models.AttributeDefinition
        fields: ClassVar = ["applies_to", "key", "label", "type", "choices", "default", "required"]
        help_texts: ClassVar = {"choices": 'JSON list of strings, e.g. ["warrior", "mage"].',
                      "default": 'JSON value; quote text, use true/false for booleans.'}


class CardForm(AttributeValuesForm):
    class Meta:
        model = models.CardTemplate
        fields: ClassVar = ["name", "text", "attributes", "effects"]


class DeckForm(DesignForm):
    class Meta:
        model = models.DeckDefinition
        fields: ClassVar = ["key", "name", "scope", "role"]


class DeckEntryForm(DesignForm):
    class Meta:
        model = models.DeckEntry
        fields: ClassVar = ["card", "count"]


class BoardForm(DesignForm):
    class Meta:
        model = models.BoardDefinition
        fields: ClassVar = ["name", "layout", "width", "height"]


class SpaceForm(AttributeValuesForm):
    class Meta:
        model = models.Space
        fields: ClassVar = ["key", "label", "x", "y", "attributes"]


class SpaceLinkForm(DesignForm):
    class Meta:
        model = models.SpaceLink
        fields: ClassVar = ["a", "b"]


class PieceForm(AttributeValuesForm):
    class Meta:
        model = models.PieceTemplate
        fields: ClassVar = ["name", "attributes", "owner_kind", "count_per_player"]


class ActionForm(DesignForm):
    class Meta:
        model = models.ActionDefinition
        fields: ClassVar = ["key", "label", "kind", "params", "effects"]


class PhaseForm(DesignForm):
    class Meta:
        model = models.PhaseDefinition
        fields: ClassVar = ["order", "name", "allowed_actions", "end_condition", "max_actions"]

