"""Exception hierarchy for rsbird."""
from __future__ import annotations


class RsBirdError(Exception):
    """Base class for all rsbird errors."""


class BirdError(RsBirdError):
    """BIRD returned an error reply (4-digit code 8xxx or 9xxx)."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(f"BIRD error {code}: {message}")
        self.code = code
        self.message = message


class InvalidArgument(RsBirdError, ValueError):
    """A command (or one of its arguments) is unsafe to send to BIRD.

    The control socket is line-oriented: a line break inside a command starts
    a second, arbitrary command. Raised *before* anything is written to the
    socket. Also a :class:`ValueError`, so callers validating input can treat
    it as one.
    """


class BirdTimeout(RsBirdError):
    """A control-socket operation exceeded its timeout."""


class ParseError(RsBirdError):
    """The parser could not make sense of a BIRD reply."""

    def __init__(self, message: str, *, raw: str | None = None) -> None:
        super().__init__(message)
        self.raw = raw
