"""Injectable clock tests for HU-020 (spec 020, plan §19).

The clock must always expose aware UTC datetimes and must be frozen only for
the duration of the context manager, including when the body raises.
"""

import ast
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from consultorio.services import access_time

FIXED_INSTANT = datetime(2026, 11, 18, 10, 0, 0, tzinfo=UTC)


def test_now_utc_returns_an_aware_utc_datetime() -> None:
    moment = access_time.now_utc()

    assert isinstance(moment, datetime)
    assert moment.tzinfo is not None
    assert moment.utcoffset() == timedelta(0)
    assert moment.tzinfo is UTC


def test_freeze_without_argument_uses_the_documented_instant() -> None:
    with access_time.freeze():
        assert access_time.now_utc() == FIXED_INSTANT
        assert access_time.now_utc().tzinfo is UTC


def test_freeze_uses_the_given_instant_and_normalizes_it_to_utc() -> None:
    instant = datetime(
        2026, 11, 18, 15, 0, 0, tzinfo=timezone(timedelta(hours=5))
    )

    with access_time.freeze(instant):
        assert access_time.now_utc() == FIXED_INSTANT
        assert access_time.now_utc().tzinfo is UTC


def test_freeze_restores_the_real_clock_after_the_context() -> None:
    with access_time.freeze():
        assert access_time.now_utc() == FIXED_INSTANT

    restored = access_time.now_utc()

    assert restored != FIXED_INSTANT
    assert restored.tzinfo is UTC


def test_freeze_restores_the_real_clock_even_when_the_body_raises() -> None:
    with pytest.raises(RuntimeError, match="boom"):
        with access_time.freeze():
            raise RuntimeError("boom")

    restored = access_time.now_utc()

    assert restored != FIXED_INSTANT
    assert restored.tzinfo is UTC


def test_freeze_restores_a_previous_freeze_after_an_exception() -> None:
    inner = datetime(2026, 11, 18, 12, 30, 0, tzinfo=UTC)

    with access_time.freeze():
        with pytest.raises(RuntimeError, match="boom"):
            with access_time.freeze(inner):
                assert access_time.now_utc() == inner
                raise RuntimeError("boom")
        assert access_time.now_utc() == FIXED_INSTANT

    assert access_time.now_utc() != FIXED_INSTANT


def test_freeze_rejects_a_naive_datetime() -> None:
    with pytest.raises(ValueError, match="zona horaria"):
        with access_time.freeze(datetime(2026, 11, 18, 10, 0, 0)):
            pass


def test_module_does_not_call_datetime_utcnow() -> None:
    module_file = access_time.__file__

    assert module_file is not None
    tree = ast.parse(Path(module_file).read_text(encoding="utf-8"))
    attributes = [
        node.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
    ]

    assert "utcnow" not in attributes
