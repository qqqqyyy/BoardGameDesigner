"""Serializable commands and domain failures, independent of any web framework."""
from copy import deepcopy
from dataclasses import asdict, dataclass, field


class IllegalAction(ValueError):
    """The submitted command is not a legal choice in the current state."""


@dataclass
class Action:
    key: str
    seat_index: int
    params: dict = field(default_factory=dict)

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        if (not isinstance(data, dict) or set(data) != {"key", "seat_index", "params"}
                or type(data["seat_index"]) is not int or not isinstance(data["key"], str)
                or not isinstance(data["params"], dict)):
            raise IllegalAction("Malformed action.")
        return cls(**deepcopy(data))
