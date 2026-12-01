"""HTTP access route tests for Spec 020 (T15).

Everything runs against a real PostgreSQL schema provided by ``pg_target`` /
``app`` / ``client`` / ``database`` (``TEST_DATABASE_URL`` is mandatory; no
``skip``/``xfail`` and no database mocks). The injectable UTC clock is frozen so
sessions, the lockout window and audit instants are deterministic.
``monkeypatch`` is used only to force the audit insert or the login service to
raise a domain outage and prove that the route maps ``AuditUnavailable`` and
``PersistenceUnavailable`` to ``503`` without partial effects.

Covered: RF-2, RF-3, RF-13, RF-19, RNF-2, RNF-12, CL-10, D3, D15 and the HTTP
part of TC-020-013/014/021/030/036. The route is the public entry point of
the Spec 020 access surface; it never audits again (``login_service`` owns the
login audit).
"""

import logging
import re
from datetime import UTC, datetime, timedelta
from http.cookies import SimpleCookie
from pathlib import Path

import pytest

from consultorio.content import access_content
from consultorio.errors import PersistenceUnavailable
from consultorio.persistence import access_repository as repository
from consultorio.services import (
    access_time,
    audit_service,
    login_service,
    password_service,
    session_service,
)
from consultorio.services.session_service import SESSION_COOKIE_NAME

FIXED = datetime(2026, 11, 18, 10, 0, 0, tzinfo=UTC)
ABSOLUTE_SECONDS = 28800
USERNAME = "psicologa"
PASSWORD = "ClaveSegura-2026"
WRONG_PASSWORD = "ClaveIncorrecta-2026"
CSRF_COOKIE_NAME = "consultorio_csrf"
LOGIN_PATH = "/acceso"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _create_account(
    database,
    username: str = USERNAME,
    role: str = "psychologist",
    *,
    password: str = PASSWORD,
    must_change_password: bool = False,
):
    return repository.insert_account(
        username,
        role,
        password_service.hash_password(password),
        database,
        must_change_password=must_change_password,
    )


def _extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match is not None, "the login form must embed the hidden CSRF field"
    return match.group(1)


def _get_login(client, *, at: datetime = FIXED):
    with access_time.freeze(at):
        return client.get(LOGIN_PATH)


def _post_login(
    client,
    *,
    username: str = USERNAME,
    password: str = PASSWORD,
    csrf_token: str | None = None,
    at: datetime = FIXED,
):
    data = {"username": username, "password": password}
    if csrf_token is not None:
        data["csrf_token"] = csrf_token
    with access_time.freeze(at):
        return client.post(LOGIN_PATH, data=data)


def _cookie_from_response(response, name: str) -> SimpleCookie | None:
    for header in response.headers.getlist("Set-Cookie"):
        if header.startswith(f"{name}="):
            parsed = SimpleCookie()
            parsed.load(header)
            return parsed[name]
    return None


def _count(database, table: str) -> int:
    with database.connection() as connection:
        row = connection.execute(
            f"SELECT count(*) AS total FROM {table}"
        ).fetchone()
    return int(row["total"])


def _audit_rows(database) -> list[dict]:
    with database.connection() as connection:
        rows = connection.execute(
            """
            SELECT id, occurred_at, actor_account_id, actor_username, action,
                   result, reason
              FROM audit_log
             ORDER BY id
            """
        ).fetchall()
    return [dict(row) for row in rows]


def _session_rows(database) -> list[dict]:
    with database.connection() as connection:
        rows = connection.execute(
            """
            SELECT id, token_hash, account_id, csrf_token, created_at,
                   last_seen_at, absolute_expires_at, revoked_at
              FROM sessions
             ORDER BY id
            """
        ).fetchall()
    return [dict(row) for row in rows]


def _assert_privacy_headers(response) -> None:
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Referrer-Policy"] == "no-referrer"


# ---------------------------------------------------------------------------
# GET /acceso — public form, CSRF cookie and privacy headers
# ---------------------------------------------------------------------------


def test_get_acceso_renders_form_with_csrf_cookie_and_headers(
    client, database
) -> None:
    response = _get_login(client)

    assert response.status_code == 200
    body = response.get_data(as_text=True)

    # Contractual literals and form structure.
    assert access_content.ACCESS_PAGE_TITLE in body
    assert access_content.ACCESS_LABEL_USERNAME in body
    assert access_content.ACCESS_LABEL_PASSWORD in body
    assert access_content.ACCESS_LOGIN_BUTTON in body
    assert 'method="post"' in body
    assert 'action="/acceso"' in body
    assert 'name="csrf_token"' in body
    assert 'autocomplete="username"' in body
    assert 'autocomplete="current-password"' in body
    assert 'type="password"' in body

    _assert_privacy_headers(response)
    # No session is created by a public GET.
    assert _cookie_from_response(response, SESSION_COOKIE_NAME) is None
    assert _count(database, "sessions") == 0

    csrf = _cookie_from_response(response, CSRF_COOKIE_NAME)
    assert csrf is not None
    assert not bool(csrf["httponly"])
    assert csrf["samesite"].lower() == "lax"
    assert csrf["path"] == "/"
    assert not bool(csrf["secure"])  # TestConfig keeps HTTP local
    assert not csrf["domain"]
    assert not csrf["max-age"]

    hidden = _extract_csrf(body)
    assert hidden.startswith(csrf.value + ".")
    assert len(hidden) > len(csrf.value) + 1


def test_get_acceso_with_invalid_or_expired_cookie_returns_200(
    client, database
) -> None:
    # An unknown cookie must never turn the public form into a 401.
    client.set_cookie(SESSION_COOKIE_NAME, "not-a-real-session-token")
    invalid = _get_login(client)
    assert invalid.status_code == 200
    assert access_content.ACCESS_PAGE_TITLE in invalid.get_data(as_text=True)
    _assert_privacy_headers(invalid)

    # An absolutely expired session is also a plain 200 with the form.
    account = _create_account(database)
    expired = session_service.create(
        account,
        database,
        absolute_seconds=60,
        now=FIXED - timedelta(minutes=5),
    )
    client.set_cookie(SESSION_COOKIE_NAME, expired.token)
    expired_response = _get_login(client)
    assert expired_response.status_code == 200
    assert access_content.ACCESS_PAGE_TITLE in expired_response.get_data(
        as_text=True
    )
    _assert_privacy_headers(expired_response)


# ---------------------------------------------------------------------------
# GET /acceso — a valid session is redirected, no new session is created
# ---------------------------------------------------------------------------


def test_get_acceso_with_valid_session_redirects_to_internal(
    client, database
) -> None:
    account = _create_account(database)
    created = session_service.create(
        account,
        database,
        absolute_seconds=ABSOLUTE_SECONDS,
        now=FIXED,
    )
    client.set_cookie(SESSION_COOKIE_NAME, created.token)

    response = _get_login(client)

    assert response.status_code == 303
    assert response.headers["Location"] == "/interno"
    _assert_privacy_headers(response)
    assert _cookie_from_response(response, SESSION_COOKIE_NAME) is None
    assert _count(database, "sessions") == 1


def test_get_acceso_with_must_change_session_redirects_to_change(
    client, database
) -> None:
    account = _create_account(database, must_change_password=True)
    created = session_service.create(
        account,
        database,
        absolute_seconds=ABSOLUTE_SECONDS,
        now=FIXED,
    )
    client.set_cookie(SESSION_COOKIE_NAME, created.token)

    response = _get_login(client)

    assert response.status_code == 303
    assert response.headers["Location"] == "/cambio-obligatorio"
    _assert_privacy_headers(response)
    assert _count(database, "sessions") == 1


# ---------------------------------------------------------------------------
# POST /acceso — correct credentials
# ---------------------------------------------------------------------------


def test_post_correct_credentials_creates_session_and_redirects(
    client, database
) -> None:
    account = _create_account(database)
    token = _extract_csrf(_get_login(client).get_data(as_text=True))

    response = _post_login(client, csrf_token=token)

    assert response.status_code == 303
    assert response.headers["Location"] == "/interno"
    _assert_privacy_headers(response)

    session_cookie = _cookie_from_response(response, SESSION_COOKIE_NAME)
    assert session_cookie is not None
    assert bool(session_cookie["httponly"])
    assert session_cookie["samesite"].lower() == "lax"
    assert not bool(session_cookie["secure"])  # TestConfig keeps HTTP local
    assert session_cookie["path"] == "/"
    assert not session_cookie["domain"]
    assert not session_cookie["max-age"]

    sessions = _session_rows(database)
    assert len(sessions) == 1
    stored = sessions[0]
    assert stored["account_id"] == account.id
    assert stored["token_hash"] == session_service.hash_token(
        session_cookie.value
    )
    # The clear token is never stored.
    assert stored["token_hash"] != session_cookie.value

    audit = _audit_rows(database)
    assert len(audit) == 1
    assert audit[0]["action"] == "login"
    assert audit[0]["result"] == "success"
    assert audit[0]["reason"] is None
    assert audit[0]["actor_username"] == USERNAME
    assert audit[0]["actor_account_id"] == account.id

    assert _count(database, "login_attempts") == 1


def test_post_correct_credentials_with_must_change_redirects_to_change(
    client, database
) -> None:
    _create_account(database, must_change_password=True)
    token = _extract_csrf(_get_login(client).get_data(as_text=True))

    response = _post_login(client, csrf_token=token)

    assert response.status_code == 303
    assert response.headers["Location"] == "/cambio-obligatorio"
    assert _cookie_from_response(response, SESSION_COOKIE_NAME) is not None


def test_session_cookie_secure_follows_config(client, database, app) -> None:
    _create_account(database)
    token = _extract_csrf(_get_login(client).get_data(as_text=True))

    # The CSRF cookie was issued over the non-secure test config; flipping the
    # flag before the POST proves the session cookie follows the configuration.
    app.config["SESSION_COOKIE_SECURE"] = True
    response = _post_login(client, csrf_token=token)

    assert response.status_code == 303
    session_cookie = _cookie_from_response(response, SESSION_COOKIE_NAME)
    assert session_cookie is not None
    assert bool(session_cookie["secure"])


def test_csrf_cookie_secure_follows_config(client, app) -> None:
    app.config["SESSION_COOKIE_SECURE"] = True

    response = _get_login(client)

    csrf = _cookie_from_response(response, CSRF_COOKIE_NAME)
    assert csrf is not None
    assert bool(csrf["secure"])


# ---------------------------------------------------------------------------
# POST /acceso — invalid credentials and unknown user
# ---------------------------------------------------------------------------


def test_post_wrong_password_and_unknown_user_share_the_same_401(
    client, database
) -> None:
    account = _create_account(database)

    wrong_token = _extract_csrf(_get_login(client).get_data(as_text=True))
    wrong = _post_login(
        client, password=WRONG_PASSWORD, csrf_token=wrong_token
    )

    missing_token = _extract_csrf(_get_login(client).get_data(as_text=True))
    missing = _post_login(
        client,
        username="fantasma",
        password=WRONG_PASSWORD,
        csrf_token=missing_token,
    )

    for response in (wrong, missing):
        assert response.status_code == 401
        body = response.get_data(as_text=True)
        assert access_content.ACCESS_INVALID_CREDENTIALS in body
        assert 'role="alert"' in body
        _assert_privacy_headers(response)
        assert _cookie_from_response(response, SESSION_COOKIE_NAME) is None

    # The username introduced by the person is preserved on the re-render.
    assert 'value="psicologa"' in wrong.get_data(as_text=True)
    assert 'value="fantasma"' in missing.get_data(as_text=True)

    assert _count(database, "sessions") == 0
    assert _count(database, "login_attempts") == 2

    audit = _audit_rows(database)
    failures = [row for row in audit if row["result"] == "failure"]
    assert len(failures) == 2
    for row in failures:
        assert row["action"] == "login"
        assert row["reason"] == "invalid_credentials"
        assert WRONG_PASSWORD not in str(row)
    by_actor = {row["actor_username"]: row for row in failures}
    assert by_actor[USERNAME]["actor_account_id"] == account.id
    assert by_actor["fantasma"]["actor_account_id"] is None


def test_invalid_credentials_issue_a_new_csrf_token(client, database) -> None:
    _create_account(database)
    first = _get_login(client)
    first_token = _extract_csrf(first.get_data(as_text=True))

    response = _post_login(
        client, password=WRONG_PASSWORD, csrf_token=first_token
    )

    new_csrf = _cookie_from_response(response, CSRF_COOKIE_NAME)
    assert new_csrf is not None
    new_token = _extract_csrf(response.get_data(as_text=True))
    assert new_token != first_token
    assert new_token.startswith(new_csrf.value + ".")


# ---------------------------------------------------------------------------
# POST /acceso — lockout
# ---------------------------------------------------------------------------


def test_post_after_five_failures_returns_429_without_session(
    client, database
) -> None:
    _create_account(database)

    for _ in range(5):
        token = _extract_csrf(_get_login(client).get_data(as_text=True))
        response = _post_login(
            client, password=WRONG_PASSWORD, csrf_token=token
        )
        assert response.status_code == 401

    token = _extract_csrf(_get_login(client).get_data(as_text=True))
    blocked = _post_login(client, password=PASSWORD, csrf_token=token)

    assert blocked.status_code == 429
    body = blocked.get_data(as_text=True)
    assert access_content.ACCESS_ACCOUNT_LOCKED in body
    assert 'role="alert"' in body
    _assert_privacy_headers(blocked)
    assert _cookie_from_response(blocked, SESSION_COOKIE_NAME) is None
    assert _cookie_from_response(blocked, CSRF_COOKIE_NAME) is not None

    assert _count(database, "sessions") == 0
    # The blocked attempt never inserts a row.
    assert _count(database, "login_attempts") == 5

    audit = _audit_rows(database)
    denials = [row for row in audit if row["result"] == "denied"]
    assert len(denials) == 1
    assert denials[0]["action"] == "login"
    assert denials[0]["reason"] == "blocked"


# ---------------------------------------------------------------------------
# POST /acceso — CSRF invalid (TC-020-021)
# ---------------------------------------------------------------------------


def test_post_without_csrf_token_returns_403_without_effects(
    client, database
) -> None:
    _create_account(database)
    _get_login(client)  # issues the double-submit cookie

    # Correct credentials are sent on purpose: only the missing token can
    # explain the denial, so no credential is verified and no session exists.
    response = _post_login(client, password=PASSWORD, csrf_token=None)

    assert response.status_code == 403
    assert access_content.ACCESS_DENIED in response.get_data(as_text=True)
    _assert_privacy_headers(response)
    assert _cookie_from_response(response, SESSION_COOKIE_NAME) is None

    assert _count(database, "sessions") == 0
    assert _count(database, "login_attempts") == 0
    audit = _audit_rows(database)
    assert len(audit) == 1
    assert audit[0]["action"] == "login"
    assert audit[0]["result"] == "denied"
    assert audit[0]["reason"] == "csrf_invalid"
    assert audit[0]["actor_username"] == USERNAME


def test_post_with_tampered_csrf_signature_returns_403(
    client, database
) -> None:
    _create_account(database)
    token = _extract_csrf(_get_login(client).get_data(as_text=True))
    nonce, _, signature = token.partition(".")
    replacement = "0" if signature[-1] != "0" else "1"
    tampered = f"{nonce}.{signature[:-1]}{replacement}"

    response = _post_login(client, password=PASSWORD, csrf_token=tampered)

    assert response.status_code == 403
    assert access_content.ACCESS_DENIED in response.get_data(as_text=True)
    _assert_privacy_headers(response)
    assert _cookie_from_response(response, SESSION_COOKIE_NAME) is None
    assert _count(database, "sessions") == 0
    assert _count(database, "login_attempts") == 0


def test_post_with_cookie_mismatch_returns_403(client, database) -> None:
    _create_account(database)
    token = _extract_csrf(_get_login(client).get_data(as_text=True))
    client.set_cookie(CSRF_COOKIE_NAME, "a-different-nonce")

    response = _post_login(client, password=PASSWORD, csrf_token=token)

    assert response.status_code == 403
    assert access_content.ACCESS_DENIED in response.get_data(as_text=True)
    assert _count(database, "sessions") == 0
    assert _count(database, "login_attempts") == 0


# ---------------------------------------------------------------------------
# POST /acceso — audit/persistence outage maps to 503 (TC-020-030 at HTTP)
# ---------------------------------------------------------------------------


def test_audit_failure_returns_503_without_partial_effects(
    client, database, monkeypatch, caplog
) -> None:
    _create_account(database)
    token = _extract_csrf(_get_login(client).get_data(as_text=True))

    def _fail_audit(*_args: object, **_kwargs: object) -> int:
        # A generic failure, not a domain error: H-1 requires login_service to
        # translate it to AuditUnavailable; without that translation the route
        # would not answer 503 and this test would fail.
        raise RuntimeError(f"audit unavailable for {USERNAME} {PASSWORD}")

    monkeypatch.setattr(
        audit_service, "write_in_transaction", _fail_audit
    )
    caplog.set_level(logging.WARNING)

    response = _post_login(client, csrf_token=token)

    assert response.status_code == 503
    body = response.get_data(as_text=True)
    assert access_content.ACCESS_OPERATION_FAILED in body
    _assert_privacy_headers(response)
    assert _cookie_from_response(response, SESSION_COOKIE_NAME) is None

    # Fail-closed: attempt, session and audit were rolled back together.
    assert _count(database, "sessions") == 0
    assert _count(database, "login_attempts") == 0
    assert _count(database, "audit_log") == 0

    # The log shows only the translated domain class name; never the original
    # message, the username or the password.
    assert "AuditUnavailable" in caplog.text
    assert "RuntimeError" not in caplog.text
    assert "audit unavailable" not in caplog.text
    assert USERNAME not in caplog.text
    assert PASSWORD not in caplog.text


def test_write_audit_failure_on_csrf_denial_returns_503(
    client, database, monkeypatch, caplog
) -> None:
    """H-1: the standalone ``write`` helper of a denial also maps to 503.

    The blocked/invalid-CSRF denials audit with ``audit_service.write``. Forcing
    that helper to fail on an invalid CSRF proves the route still answers 503
    with the contractual literal and leaks no message, username or password.
    """
    _create_account(database)
    _get_login(client)  # issues the double-submit cookie only

    def _fail_write(*_args: object, **_kwargs: object) -> int:
        raise RuntimeError(f"audit unavailable for {USERNAME} {PASSWORD}")

    monkeypatch.setattr(audit_service, "write", _fail_write)
    caplog.set_level(logging.WARNING)

    # No csrf_token field -> invalid CSRF -> ``_write_login_audit`` -> ``write``.
    response = _post_login(client, password=PASSWORD, csrf_token=None)

    assert response.status_code == 503
    assert access_content.ACCESS_OPERATION_FAILED in response.get_data(
        as_text=True
    )
    _assert_privacy_headers(response)
    assert _cookie_from_response(response, SESSION_COOKIE_NAME) is None

    # The denial has no business effect: nothing survives.
    assert _count(database, "sessions") == 0
    assert _count(database, "login_attempts") == 0
    assert _count(database, "audit_log") == 0

    # Only the translated domain class name is logged.
    assert "AuditUnavailable" in caplog.text
    assert "RuntimeError" not in caplog.text
    assert "audit unavailable" not in caplog.text
    assert USERNAME not in caplog.text
    assert PASSWORD not in caplog.text


def test_persistence_unavailable_from_login_service_returns_503(
    client, database, monkeypatch, caplog
) -> None:
    """H-1: a direct PersistenceUnavailable from the service still maps to 503."""
    _create_account(database)
    token = _extract_csrf(_get_login(client).get_data(as_text=True))

    def _fail_authenticate(*_args: object, **_kwargs: object):
        raise PersistenceUnavailable(
            f"database unavailable for {USERNAME} {PASSWORD}"
        )

    monkeypatch.setattr(login_service, "authenticate", _fail_authenticate)
    caplog.set_level(logging.WARNING)

    response = _post_login(client, csrf_token=token)

    assert response.status_code == 503
    assert access_content.ACCESS_OPERATION_FAILED in response.get_data(
        as_text=True
    )
    _assert_privacy_headers(response)
    assert _cookie_from_response(response, SESSION_COOKIE_NAME) is None

    # No business effect is written when authentication cannot run.
    assert _count(database, "sessions") == 0
    assert _count(database, "login_attempts") == 0
    assert _count(database, "audit_log") == 0

    assert "PersistenceUnavailable" in caplog.text
    assert "database unavailable" not in caplog.text
    assert USERNAME not in caplog.text
    assert PASSWORD not in caplog.text


# ---------------------------------------------------------------------------
# static/js/auth.js — double-submit guard
# ---------------------------------------------------------------------------


def test_auth_js_has_the_double_submit_guard(app) -> None:
    script_path = Path(app.static_folder) / "js" / "auth.js"
    script = script_path.read_text(encoding="utf-8")

    assert "preventDefault" in script
    assert "disabled = true" in script
    assert "aria-busy" in script
    assert "form.submit()" in script
    # No client-side token generation/storage/rewriting: the hidden CSRF field
    # rendered by the server is submitted untouched, and nothing is persisted in
    # the browser (no cookies, no Web Storage, no ES modules).
    assert "new_login_token" not in script
    assert "document.cookie" not in script
    assert "csrf_token" not in script
    assert "localStorage" not in script
    assert "sessionStorage" not in script
    assert "import " not in script
