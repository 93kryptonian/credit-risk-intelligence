"""One place for "now", so tests and the demonstration seed can supply the
time on insert. History tables are insert-only, so timestamps cannot be
corrected afterwards."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable

_override: Callable[[], datetime] | None = None


def now() -> datetime:
    return _override() if _override is not None else datetime.now(timezone.utc)


def set_clock(fn: Callable[[], datetime] | None) -> None:
    """Use ``fn`` as the clock, or restore the real one with ``None``."""
    global _override
    _override = fn
