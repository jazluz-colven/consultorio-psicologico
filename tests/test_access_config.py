"""Access configuration tests for HU-020 (spec 020, plan §9.3).

The access-security settings must fail explicitly when invalid: a silent
fallback could weaken session expiry, login lockout or CSRF. Each case runs a
fresh Python process so the module-level ``Config`` load is exercised exactly
as it happens at startup, without reloading ``consultorio.config`` inside the
test session.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent

ACCESS_ENV_VARS = (
    "APP_ENV",
    "SESSION_IDLE_SECONDS",
    "SESSION_ABSOLUTE_SECONDS",
    "LOGIN_MAX_ATTEMPTS",
    "LOGIN_WINDOW_SECONDS",
    "SESSION_COOKIE_SECURE",
    "AUDIT_RETENTION_DAYS",
    "CSRF_SECRET",
    "SECRET_KEY",
    # Retired in spec 020 T20, but still scrubbed for hygiene/security: a
    # leftover value from the operator environment must not leak into the
    # isolated process (RNF-7).
    "CONSULTORIO_ADMIN_TOKEN",
    # Never inherit operational secrets into the isolated process (RNF-7):
    # a failure must not be able to dump them into the pytest report.
    "AUTOMATION_WEBHOOK_AUTH_HEADER",
    "AUTOMATION_WEBHOOK_URL",
    # Keep unrelated configuration from interfering with the isolated load.
    "DATABASE_URL",
)

CONFIG_VALUE_NAMES = (
    "SESSION_IDLE_SECONDS",
    "SESSION_ABSOLUTE_SECONDS",
    "LOGIN_MAX_ATTEMPTS",
    "LOGIN_WINDOW_SECONDS",
    "SESSION_COOKIE_SECURE",
    "AUDIT_RETENTION_DAYS",
    "CSRF_SECRET",
    "SECRET_KEY",
)

INTEGER_SETTINGS = (
    "SESSION_IDLE_SECONDS",
    "SESSION_ABSOLUTE_SECONDS",
    "LOGIN_MAX_ATTEMPTS",
    "LOGIN_WINDOW_SECONDS",
    "AUDIT_RETENTION_DAYS",
)


def _clean_env(**overrides: str) -> dict[str, str]:
    env = os.environ.copy()
    for name in ACCESS_ENV_VARS:
        env.pop(name, None)
    env.update(overrides)
    return env


def _run_python(code: str, **overrides: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        env=_clean_env(**overrides),
        capture_output=True,
        text=True,
        timeout=60,
    )


def _import_config(**overrides: str) -> subprocess.CompletedProcess[str]:
    return _run_python("import consultorio.config", **overrides)


def _config_payload(**overrides: str) -> dict[str, Any]:
    code = (
        "import json\n"
        "from consultorio.config import Config, TestConfig\n"
        f"names = {CONFIG_VALUE_NAMES!r}\n"
        "print(json.dumps({\n"
        "    'Config': {name: getattr(Config, name) for name in names},\n"
        "    'TestConfig': {\n"
        "        'TESTING': TestConfig.TESTING,\n"
        "        'SESSION_COOKIE_SECURE': TestConfig.SESSION_COOKIE_SECURE,\n"
        "        'CSRF_SECRET': TestConfig.CSRF_SECRET,\n"
        "    },\n"
        "}))\n"
    )
    result = _run_python(code, **overrides)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_defaults_are_exact() -> None:
    payload = _config_payload()

    assert payload["Config"] == {
        "SESSION_IDLE_SECONDS": 1800,
        "SESSION_ABSOLUTE_SECONDS": 28800,
        "LOGIN_MAX_ATTEMPTS": 5,
        "LOGIN_WINDOW_SECONDS": 900,
        "SESSION_COOKIE_SECURE": True,
        "AUDIT_RETENTION_DAYS": 365,
        "CSRF_SECRET": "",
        "SECRET_KEY": "",
    }


def test_valid_environment_overrides_are_read() -> None:
    payload = _config_payload(
        SESSION_IDLE_SECONDS="60",
        SESSION_ABSOLUTE_SECONDS="120",
        LOGIN_MAX_ATTEMPTS="3",
        LOGIN_WINDOW_SECONDS="30",
        SESSION_COOKIE_SECURE="no",
        AUDIT_RETENTION_DAYS="90",
        CSRF_SECRET="environment-csrf-test",
        SECRET_KEY="environment-secret-test",
    )

    assert payload["Config"] == {
        "SESSION_IDLE_SECONDS": 60,
        "SESSION_ABSOLUTE_SECONDS": 120,
        "LOGIN_MAX_ATTEMPTS": 3,
        "LOGIN_WINDOW_SECONDS": 30,
        "SESSION_COOKIE_SECURE": False,
        "AUDIT_RETENTION_DAYS": 90,
        "CSRF_SECRET": "environment-csrf-test",
        "SECRET_KEY": "environment-secret-test",
    }


@pytest.mark.parametrize("name", INTEGER_SETTINGS)
@pytest.mark.parametrize("raw", ["abc", "", "   ", "0", "-1"])
def test_invalid_positive_integer_fails_to_load(name: str, raw: str) -> None:
    result = _import_config(**{name: raw})

    assert result.returncode != 0
    assert "ValueError" in result.stderr
    assert name in result.stderr


@pytest.mark.parametrize(
    ("idle", "absolute"),
    [(1800, 1800), (1800, 60), (28800, 1800)],
)
def test_absolute_session_must_be_greater_than_idle(
    idle: int, absolute: int
) -> None:
    result = _import_config(
        SESSION_IDLE_SECONDS=str(idle),
        SESSION_ABSOLUTE_SECONDS=str(absolute),
    )

    assert result.returncode != 0
    assert "ValueError" in result.stderr
    assert "SESSION_ABSOLUTE_SECONDS" in result.stderr
    assert "SESSION_IDLE_SECONDS" in result.stderr


@pytest.mark.parametrize("raw", ["maybe", "", "  ", "2"])
def test_invalid_secure_cookie_boolean_fails_to_load(raw: str) -> None:
    result = _import_config(SESSION_COOKIE_SECURE=raw)

    assert result.returncode != 0
    assert "ValueError" in result.stderr
    assert "SESSION_COOKIE_SECURE" in result.stderr


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("true", True),
        ("TRUE", True),
        ("1", True),
        ("yes", True),
        ("on", True),
        ("false", False),
        ("FALSE", False),
        ("0", False),
        ("no", False),
        ("off", False),
    ],
)
def test_secure_cookie_accepts_common_boolean_spellings(
    raw: str, expected: bool
) -> None:
    payload = _config_payload(SESSION_COOKIE_SECURE=raw)

    assert payload["Config"]["SESSION_COOKIE_SECURE"] is expected


def test_production_rejects_insecure_cookie() -> None:
    result = _import_config(
        APP_ENV="production",
        SESSION_COOKIE_SECURE="false",
        CSRF_SECRET="csrf-test-value-not-production",
    )

    assert result.returncode != 0
    assert "RuntimeError" in result.stderr
    assert "SESSION_COOKIE_SECURE" in result.stderr
    assert "csrf-test-value-not-production" not in result.stderr


def test_production_accepts_secure_cookie_with_csrf_secret() -> None:
    result = _import_config(
        APP_ENV=" Production ",
        SESSION_COOKIE_SECURE="true",
        CSRF_SECRET="csrf-test-value-not-production",
    )

    assert result.returncode == 0, result.stderr


def test_production_requires_csrf_secret_or_secret_key() -> None:
    result = _import_config(
        APP_ENV="production",
        SESSION_COOKIE_SECURE="true",
    )

    assert result.returncode != 0
    assert "RuntimeError" in result.stderr
    assert "CSRF_SECRET" in result.stderr
    assert "SECRET_KEY" in result.stderr


def test_production_accepts_secret_key_when_csrf_secret_is_missing() -> None:
    result = _import_config(
        APP_ENV="production",
        SESSION_COOKIE_SECURE="true",
        SECRET_KEY="secret-key-test-value-not-production",
    )

    assert result.returncode == 0, result.stderr


def test_test_config_is_local_and_does_not_inherit_admin_token() -> None:
    from consultorio.config import Config, TestConfig

    payload = _config_payload()
    test_config = payload["TestConfig"]

    assert test_config["TESTING"] is True
    assert test_config["SESSION_COOKIE_SECURE"] is False
    assert isinstance(test_config["CSRF_SECRET"], str)
    assert test_config["CSRF_SECRET"]
    assert "test" in test_config["CSRF_SECRET"].lower()
    assert test_config["CSRF_SECRET"] != payload["Config"]["CSRF_SECRET"]
    # Spec 020 T20: the shared token is retired from Config and TestConfig.
    assert not hasattr(Config, "CONSULTORIO_ADMIN_TOKEN")
    assert not hasattr(TestConfig, "CONSULTORIO_ADMIN_TOKEN")
