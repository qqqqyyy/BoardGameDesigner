"""Reusable schema validation shared by ModelForms and domain services."""
from copy import deepcopy

from django.core.exceptions import ValidationError


def validate_attribute_value(definition, value):
    """Exact types prevent Python's bool subclass from passing integer validation."""
    if type(value) is not {"int": int, "text": str, "bool": bool, "choice": str}.get(definition.type):
        raise ValidationError(f"{definition.key}: expected {definition.type}.")
    if definition.type == "choice" and value not in definition.choices:
        raise ValidationError(f"{definition.key}: select one of the configured choices.")


def validate_attributes(game, applies_to, attributes):
    """Return a fresh normalized dict; None means no default, unlike false or zero.

    Model.clean() and frontend forms can share this without saving database rows.
    Missing required values and unknown keys raise Django ValidationError.
    """
    if not isinstance(attributes, dict):
        raise ValidationError("Attributes must be a JSON object.")
    result = deepcopy(attributes)
    definitions = list(game.attribute_definitions.filter(applies_to=applies_to))
    keys = {d.key for d in definitions}
    errors = [f"Unknown attribute: {key}." for key in result if key not in keys]
    for definition in definitions:
        if definition.key not in result:
            if definition.default is not None:
                result[definition.key] = deepcopy(definition.default)
            elif definition.required:
                errors.append(f"{definition.key}: required attribute is missing.")
                continue
            else:
                continue
        try:
            validate_attribute_value(definition, result[definition.key])
        except ValidationError as exc:
            errors.extend(exc.messages)
    if errors:
        raise ValidationError(errors)
    return result
