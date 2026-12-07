"""Domain errors shared by services and their HTTP or CLI callers."""
from .engine import IllegalAction


class StaleSession(ValueError):
    """Another request changed this session since the caller rendered it."""


class InvalidGame(ValueError):
    """A design or seat configuration cannot start a session."""


class SessionNotFound(ValueError):
    """The requested play-test session does not exist."""


__all__ = ["GameFileError", "IllegalAction", "InvalidGame", "SessionNotFound", "StaleSession"]


class GameFileError(ValueError):
    """All file problems, suitable for an HTML list or a command-line error."""

    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__("\n".join(self.problems))
