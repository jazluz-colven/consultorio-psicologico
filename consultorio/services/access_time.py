"""Injectable UTC clock for HU-020 (spec 020, plan §19).

All access timestamps (sessions, lockout windows and audit) are computed from
``now_utc()`` so tests can freeze time deterministically. This module has no
Flask, database or third-party dependency and never uses ``datetime.utcnow()``.
"""

from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Iterator

# Documented test instant (plan §19): 2026-11-18T10:00:00Z.
FIXED_INSTANT: datetime = datetime(2026, 11, 18, 10, 0, 0, tzinfo=UTC)

_frozen_instant: datetime | None = None


def now_utc() -> datetime:
    """Return the current instant as an aware UTC ``datetime``.

    While ``freeze()`` is active it returns the frozen instant instead.
    """
    if _frozen_instant is not None:
        return _frozen_instant
    return datetime.now(UTC)


def _normalize_utc(instant: datetime) -> datetime:
    """Return ``instant`` converted to UTC, rejecting naive datetimes."""
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise ValueError(
            "El instante de congelación debe incluir zona horaria (aware)."
        )
    return instant.astimezone(UTC)


@contextmanager
def freeze(instant: datetime | None = None) -> Iterator[None]:
    """Freeze ``now_utc()`` inside the context.

    Without an argument the documented ``FIXED_INSTANT`` is used. Aware
    instants are normalized to UTC; naive ones raise ``ValueError``. The
    previous clock state is restored on exit, including when an exception is
    raised inside the context.
    """
    global _frozen_instant
    target = FIXED_INSTANT if instant is None else _normalize_utc(instant)
    previous = _frozen_instant
    _frozen_instant = target
    try:
        yield
    finally:
        _frozen_instant = previous
