"""Spec 020 T20 (RF-17, CL-4, D10, plan §9.1-§9.2).

The shared ``CONSULTORIO_ADMIN_TOKEN`` is retired: ``Config``/``TestConfig`` no
longer expose it, a leftover environment variable does not break the boot (it is
ignored with a fixed ``WARNING`` that never includes its value) and none of the
old delivery paths (``?token=``, ``X-Admin-Token``, ``admin_token``) authorizes
anything without a real session.

Every request here is anonymous, so the guard answers ``401`` before any
persistence is needed; no PostgreSQL mock is used.
"""

import logging

from consultorio import create_app
from consultorio.config import Config, TestConfig
from consultorio.content import access_content

WARNING_MESSAGE = (
    "CONSULTORIO_ADMIN_TOKEN está definida y ya no se usa; "
    "retírala del entorno."
)
LEGACY_TOKEN = "legacy-token"
MISSING_APPOINTMENT_ID = 999999


def _build_app(monkeypatch) -> object:
    """Create the app with no DSN so the test never touches a real database.

    ``TestConfig`` is still the settings object under test; ``DATABASE_URL`` is
    forced to the empty string (as the shared ``app`` fixture does) so the
    startup bootstrap tolerates the absent database instead of resolving the
    operator DSN from the environment.
    """
    monkeypatch.setattr(TestConfig, "DATABASE_URL", "")
    return create_app(TestConfig)


def test_config_and_test_config_do_not_expose_legacy_token() -> None:
    assert not hasattr(Config, "CONSULTORIO_ADMIN_TOKEN")
    assert not hasattr(TestConfig, "CONSULTORIO_ADMIN_TOKEN")


def test_create_app_warns_when_legacy_token_is_defined(
    monkeypatch, caplog
) -> None:
    monkeypatch.setenv("CONSULTORIO_ADMIN_TOKEN", LEGACY_TOKEN)

    with caplog.at_level(logging.WARNING):
        application = _build_app(monkeypatch)

    assert application is not None
    assert WARNING_MESSAGE in caplog.text
    assert LEGACY_TOKEN not in caplog.text


def test_create_app_does_not_warn_without_legacy_token(
    monkeypatch, caplog
) -> None:
    monkeypatch.delenv("CONSULTORIO_ADMIN_TOKEN", raising=False)

    with caplog.at_level(logging.WARNING):
        _build_app(monkeypatch)

    assert WARNING_MESSAGE not in caplog.text


def test_legacy_token_does_not_authorize_without_session(
    monkeypatch, caplog
) -> None:
    monkeypatch.setenv("CONSULTORIO_ADMIN_TOKEN", LEGACY_TOKEN)

    with caplog.at_level(logging.WARNING):
        application = _build_app(monkeypatch)
    assert WARNING_MESSAGE in caplog.text
    assert LEGACY_TOKEN not in caplog.text

    client = application.test_client()
    detail_path = f"/admin/citas/{MISSING_APPOINTMENT_ID}"
    responses = (
        client.get(detail_path),
        client.get(detail_path, query_string={"token": LEGACY_TOKEN}),
        client.get(detail_path, headers={"X-Admin-Token": LEGACY_TOKEN}),
    )

    for response in responses:
        assert response.status_code == 401
        assert access_content.ACCESS_SESSION_EXPIRED in response.get_data(
            as_text=True
        )
