"""Domain errors shared by services and their HTTP or CLI callers."""
from .engine import IllegalAction


class StaleSession(ValueError):
    """Another request changed this session since the caller rendered it."""


class InvalidGame(ValueError):
    """A design or seat configuration cannot start a session."""


class SessionNotFound(ValueError):
    """The requested play-test session does not exist."""


__all__ = ["IllegalAction", "InvalidGame", "SessionNotFound", "StaleSession"]
