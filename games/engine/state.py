"""Dataclasses own mutable state; JSON snapshots never share their containers."""
from copy import deepcopy
from dataclasses import asdict, dataclass, field


@dataclass
class PlayerState:
    name: str
    hand: list = field(default_factory=list)
    counters: dict = field(default_factory=dict)
    zones: dict = field(default_factory=dict)

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        return cls(**deepcopy(data))


@dataclass
class GameState:
    seed: int
    players: list[PlayerState]
    turn: int = 1
    active_seat: int = 0
    phase_index: int = 0
    actions_this_phase: int = 0
    decks: dict = field(default_factory=dict)
    pieces: dict = field(default_factory=dict)
    rng_counter: int = 0
    finished: bool = False
    winner: int | None = None

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        values = deepcopy(data)
        values["players"] = [PlayerState.from_dict(p) for p in values["players"]]
        return cls(**values)
