"""Logout and internal landing tests for Spec 020 (T17).

Everything runs against a real PostgreSQL schema provided by ``app`` /
``client`` / ``database`` (``TEST_DATABASE_URL`` is mandatory; no
``skip``/``xfail`` and no database mocks). The injectable UTC clock is frozen so
the revocation instant and the audit timestamp are deterministic.
``monkeypatch`` is used only to force the logout audit or the revocation to fail
and prove the best-effort / D18 behaviour.

Covered: RF-1, RF-4, RF-12, RF-14, RF-19, RF-22, CL-12, D15, D18 and
TC-020-033/036.

* ``POST /salir`` lives in the public ``auth`` blueprint, outside the protected
  blueprint, so it stays reachable while ``must_change_password`` is active
  (N3). It resolves the session, validates the session CSRF, revokes **only**
  the current session and deletes the cookie. Its audit is best-effort (the
  only RF-22 exception) and a database outage on the session resolution or the
  revocation still clears the cookie and redirects with the existing
  ``ACCESS_OPERATION_FAILED`` literal (D18).
* ``GET /interno`` is the minimal safe landing (D15): no session -> ``401``,
  ``must_change_password`` -> ``303 /cambio-obligatorio``, both internal roles
  -> ``200``. It never lists patients or appointments.
* The generic ``403`` of ``deny`` now offers the safe ``/acceso`` path
  (RF-19/H3) without changing the contractual ``ACCESS_DENIED`` literal.
"""

import logging
from datetime import UTC, datetime
from http.cookies import SimpleCookie
from urllib.parse import parse_qs, urlparse

import pytest

from consultorio.content import access_content
from consultorio.errors import PersistenceUnavailable
from consultorio.persistence import access_repository as repository
from consultorio.services import (
    access_time,
    audit_service,
    password_service,
    session_service,
)
from consultorio.services.session_service import SESSION_COOKIE_NAME
from consultorio.web import auth as auth_module

FIXED = datetime(2026, 11, 18, 10, 0, 0, tzinfo=UTC)
ABSOLUTE_SECONDS = 28800
IDLE_SECONDS = 1800
USERNAME = "psicologa"
PASSWORD = "ClaveSegura-2026"
OTHER_PASSWORD = "ClaveOtraSegura-2026"
INTERNAL_PATH = "/interno"
LOGOUT_PATH = "/salir"
LOGIN_PATH = "/acceso"
CHANGE_PATH = "/cambio-obligatorio"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _create_account(
    database,
    *,
    username: str = USERNAME,
    role: str = "psychologist",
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


def _create_session(
    database,
    account,
    *,
    now: datetime = FIXED,
    absolute_seconds: int = ABSOLUTE_SECONDS,
):
    return session_service.create(
        account,
        database,
        absolute_seconds=absolute_seconds,
        now=now,
    )


def _get(client, path: str, token: str | None, *, at: datetime = FIXED):
    if token is not None:
        client.set_cookie(SESSION_COOKIE_NAME, token)
    with access_time.freeze(at):
        return client.get(path)


def _post_logout(
    client,
    token: str | None,
    csrf_token: str | None,
    *,
    at: datetime = FIXED,
):
    if token is not None:
        client.set_cookie(SESSION_COOKIE_NAME, token)
    data = {}
    if csrf_token is not None:
        data["csrf_token"] = csrf_token
    with access_time.freeze(at):
        return client.post(LOGOUT_PATH, data=data)


def _cookie_from_response(response, name: str) -> SimpleCookie | None:
    for header in response.headers.getlist("Set-Cookie"):
        if header.startswith(f"{name}="):
            parsed = SimpleCookie()
            parsed.load(header)
            return parsed[name]
    return None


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


def _session_row(database, session_id: int) -> dict:
    with database.connection() as connection:
        row = connection.execute(
            """
            SELECT id, token_hash, account_id, csrf_token, created_at,
                   last_seen_at, absolute_expires_at, revoked_at
              FROM sessions
             WHERE id = %s
            """,
            (session_id,),
        ).fetchone()
    return dict(row)


def _validate(token: str, database, *, at: datetime = FIXED):
    with access_time.freeze(at):
        return session_service.validate(
            token,
            database,
            idle_seconds=IDLE_SECONDS,
        )


def _assert_privacy_headers(response) -> None:
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Referrer-Policy"] == "no-referrer"


def _assert_deleted_session_cookie(response, *, secure: bool = False) -> None:
    cookie = _cookie_from_response(response, SESSION_COOKIE_NAME)
    assert cookie is not None, "logout must delete the session cookie"
    assert cookie.value == ""
    assert cookie["max-age"] == "0"
    assert cookie["expires"]  # an explicit past expiry is also sent
    assert cookie["path"] == "/"
    assert not cookie["domain"]
    assert bool(cookie["httponly"])
    assert cookie["samesite"].lower() == "lax"
    assert bool(cookie["secure"]) is secure


def _notice_location(response) -> str | None:
    location = response.headers.get("Location", "")
    query = parse_qs(urlparse(location).query)
    values = query.get("notice")
    return values[0] if values else None


# ---------------------------------------------------------------------------
# GET /interno — landing mínima
# ---------------------------------------------------------------------------


def test_get_interno_without_session_returns_401(client, database) -> None:
    response = _get(client, INTERNAL_PATH, None)

    assert response.status_code == 401
    body = response.get_data(as_text=True)
    assert access_content.ACCESS_SESSION_EXPIRED in body
    assert 'href="/acceso"' in body
    _assert_privacy_headers(response)
    assert _audit_rows(database) == []


def test_get_interno_with_must_change_redirects_to_change(
    client, database
) -> None:
    account = _create_account(database, must_change_password=True)
    created = _create_session(database, account)

    response = _get(client, INTERNAL_PATH, created.token)

    assert response.status_code == 303
    assert response.headers["Location"] == CHANGE_PATH
    _assert_privacy_headers(response)
    # A redirect to the forced change is not a denial and is not audited.
    assert _audit_rows(database) == []


@pytest.mark.parametrize(
    ("username", "role"),
    (("admin", "administrator"), ("psicologa", "psychologist")),
)
def test_get_interno_allows_both_roles(
    client, database, username: str, role: str
) -> None:
    account = _create_account(database, username=username, role=role)
    created = _create_session(database, account)

    response = _get(client, INTERNAL_PATH, created.token)

    assert response.status_code == 200
    body = response.get_data(as_text=True)

    # Minimal landing: title, logout form with the session CSRF token and a
    # safe link back to the public home page. No appointment listing.
    assert access_content.ACCESS_PAGE_TITLE in body
    assert access_content.ACCESS_LOGOUT_BUTTON in body
    assert 'method="post"' in body
    assert f'action="{LOGOUT_PATH}"' in body
    assert 'name="csrf_token"' in body
    assert f'value="{created.session.csrf_token}"' in body
    assert 'href="/"' in body
    assert "/citas/" not in body
    assert "appointment" not in body.lower()

    _assert_privacy_headers(response)
    # Opening the landing is not one of the audited business actions.
    assert _audit_rows(database) == []


# ---------------------------------------------------------------------------
# POST /salir — gates: session and CSRF
# ---------------------------------------------------------------------------


def test_post_salir_without_session_returns_401(client, database) -> None:
    response = _post_logout(client, None, None)

    assert response.status_code == 401
    body = response.get_data(as_text=True)
    assert access_content.ACCESS_SESSION_EXPIRED in body
    assert 'href="/acceso"' in body
    _assert_privacy_headers(response)
    assert _cookie_from_response(response, SESSION_COOKIE_NAME) is None
    assert _audit_rows(database) == []


def test_post_salir_without_csrf_returns_403_and_keeps_session(
    client, database
) -> None:
    account = _create_account(database)
    created = _create_session(database, account)

    response = _post_logout(client, created.token, None)

    assert response.status_code == 403
    body = response.get_data(as_text=True)
    assert access_content.ACCESS_DENIED in body
    # H3/RF-19: the generic 403 offers a safe path (no new copy).
    assert 'href="/acceso"' in body
    assert access_content.ACCESS_LOGIN_BUTTON in body
    _assert_privacy_headers(response)
    assert _cookie_from_response(response, SESSION_COOKIE_NAME) is None

    # No effect: the session is still valid and no logout row was written.
    assert _validate(created.token, database) is not None
    rows = _audit_rows(database)
    assert len(rows) == 1
    assert rows[0]["action"] == "access_denied"
    assert rows[0]["result"] == "denied"
    assert rows[0]["reason"] == "csrf_invalid"
    assert rows[0]["actor_username"] == USERNAME
    assert rows[0]["actor_account_id"] == account.id
    assert PASSWORD not in str(rows[0])
    assert created.token not in str(rows[0])


def test_post_salir_with_foreign_csrf_returns_403_and_keeps_session(
    client, database
) -> None:
    account = _create_account(database)
    created = _create_session(database, account)

    other = _create_account(database, username="admin", role="administrator")
    other_session = _create_session(database, other)

    response = _post_logout(
        client, created.token, other_session.session.csrf_token
    )

    assert response.status_code == 403
    assert access_content.ACCESS_DENIED in response.get_data(as_text=True)
    _assert_privacy_headers(response)
    assert _validate(created.token, database) is not None

    rows = _audit_rows(database)
    assert len(rows) == 1
    assert rows[0]["action"] == "access_denied"
    assert rows[0]["reason"] == "csrf_invalid"
    assert rows[0]["actor_account_id"] == account.id


# ---------------------------------------------------------------------------
# POST /salir — valid logout (TC-020-033, RF-4)
# ---------------------------------------------------------------------------


def test_post_salir_revokes_session_clears_cookie_and_audits(
    client, database
) -> None:
    account = _create_account(database)
    created = _create_session(database, account)

    response = _post_logout(
        client, created.token, created.session.csrf_token
    )

    assert response.status_code == 303
    assert response.headers["Location"] == LOGIN_PATH
    _assert_privacy_headers(response)
    _assert_deleted_session_cookie(response)

    # The server-side session no longer authorizes (RF-4, NRF-5).
    assert _validate(created.token, database) is None
    row = _session_row(database, created.session.id)
    assert row["revoked_at"] == FIXED

    rows = _audit_rows(database)
    assert len(rows) == 1
    assert rows[0]["action"] == "logout"
    assert rows[0]["result"] == "success"
    assert rows[0]["reason"] is None
    assert rows[0]["actor_username"] == USERNAME
    assert rows[0]["actor_account_id"] == account.id
    assert created.token not in str(rows[0])
    assert created.session.csrf_token not in str(rows[0])
    assert PASSWORD not in str(rows[0])


def test_post_salir_only_revokes_current_session(client, database) -> None:
    """CL-12: a second simultaneous session of the same account stays valid."""
    account = _create_account(database)
    first = _create_session(database, account)
    second = _create_session(database, account)

    response = _post_logout(client, first.token, first.session.csrf_token)

    assert response.status_code == 303
    assert _validate(first.token, database) is None
    assert _validate(second.token, database) is not None

    first_row = _session_row(database, first.session.id)
    second_row = _session_row(database, second.session.id)
    assert first_row["revoked_at"] == FIXED
    assert second_row["revoked_at"] is None

    rows = _audit_rows(database)
    assert len(rows) == 1
    assert rows[0]["action"] == "logout"
    assert rows[0]["result"] == "success"


def test_post_salir_works_with_must_change_password(client, database) -> None:
    """N3: logout is reachable while the forced-change mark is active."""
    account = _create_account(database, must_change_password=True)
    created = _create_session(database, account)

    response = _post_logout(
        client, created.token, created.session.csrf_token
    )

    assert response.status_code == 303
    assert response.headers["Location"] == LOGIN_PATH
    _assert_privacy_headers(response)
    _assert_deleted_session_cookie(response)
    assert _validate(created.token, database) is None
    assert _session_row(database, created.session.id)["revoked_at"] == FIXED

    rows = _audit_rows(database)
    assert len(rows) == 1
    assert rows[0]["action"] == "logout"
    assert rows[0]["result"] == "success"


def test_post_salir_session_cookie_secure_follows_config(
    client, database, app
) -> None:
    account = _create_account(database)
    created = _create_session(database, account)
    app.config["SESSION_COOKIE_SECURE"] = True

    response = _post_logout(
        client, created.token, created.session.csrf_token
    )

    assert response.status_code == 303
    _assert_deleted_session_cookie(response, secure=True)


# ---------------------------------------------------------------------------
# POST /salir — best-effort audit (RF-22 exception)
# ---------------------------------------------------------------------------


def test_post_salir_audit_failure_still_revokes_and_logs_warning(
    client, database, monkeypatch, caplog
) -> None:
    account = _create_account(database)
    created = _create_session(database, account)

    def _fail_write(*_args: object, **_kwargs: object) -> int:
        raise RuntimeError(
            f"audit unavailable {created.token} "
            f"{created.session.csrf_token} {PASSWORD}"
        )

    monkeypatch.setattr(audit_service, "write", _fail_write)
    caplog.set_level(logging.WARNING)

    response = _post_logout(
        client, created.token, created.session.csrf_token
    )

    assert response.status_code == 303
    assert response.headers["Location"] == LOGIN_PATH
    _assert_privacy_headers(response)
    _assert_deleted_session_cookie(response)

    # The session is revoked even though the audit row failed (RF-22 exception).
    assert _validate(created.token, database) is None
    assert _session_row(database, created.session.id)["revoked_at"] == FIXED
    assert _audit_rows(database) == []

    # The failure is not silenced: a WARNING is logged without secrets.
    assert "Auditoría no registrada" in caplog.text
    assert "RuntimeError" in caplog.text
    assert created.token not in caplog.text
    assert created.session.csrf_token not in caplog.text
    assert PASSWORD not in caplog.text
    assert "audit unavailable" not in caplog.text


# ---------------------------------------------------------------------------
# POST /salir — database outage on revocation (D18)
# ---------------------------------------------------------------------------


def test_post_salir_revoke_failure_clears_cookie_and_redirects_with_notice(
    client, database, monkeypatch, caplog
) -> None:
    account = _create_account(database)
    created = _create_session(database, account)

    def _fail_revoke(*_args: object, **_kwargs: object) -> bool:
        raise RuntimeError(
            f"database unavailable {created.token} {PASSWORD}"
        )

    monkeypatch.setattr(session_service, "revoke", _fail_revoke)
    caplog.set_level(logging.WARNING)

    response = _post_logout(
        client, created.token, created.session.csrf_token
    )

    # D18: logout is never blocked; the cookie is still deleted and a notice
    # is attached to the redirect using an existing contractual literal.
    assert response.status_code == 303
    assert response.headers["Location"].startswith(LOGIN_PATH)
    assert _notice_location(response) == "logout_failed"
    _assert_privacy_headers(response)
    _assert_deleted_session_cookie(response)

    # The revocation could not run, so no false success audit is written.
    assert _session_row(database, created.session.id)["revoked_at"] is None
    assert _audit_rows(database) == []

    assert "Cierre de sesión no completado" in caplog.text
    assert "RuntimeError" in caplog.text
    assert created.token not in caplog.text
    assert PASSWORD not in caplog.text
    assert "database unavailable" not in caplog.text

    # Following the redirect shows the existing operation-failed literal.
    notice_page = client.get(
        response.headers["Location"], follow_redirects=True
    )
    assert notice_page.status_code == 200
    assert access_content.ACCESS_OPERATION_FAILED in notice_page.get_data(
        as_text=True
    )
    assert created.token not in notice_page.get_data(as_text=True)


def test_post_salir_resolution_failure_clears_cookie_and_redirects_with_notice(
    client, database, monkeypatch, caplog
) -> None:
    """D18: a failure before the session is resolved still clears the cookie.

    The route resolves the session before the revocation ``try``. If that
    resolution raises ``PersistenceUnavailable`` the global handler would answer
    ``503`` and leave the cookie in place, so the logout wraps it explicitly:
    the cookie is expired, the fixed notice is attached to ``303 /acceso`` and
    no audit row is written (there is no actor and no real success).
    """
    account = _create_account(database)
    created = _create_session(database, account)
    original_current_session = auth_module.current_session

    def _fail_resolution(*_args: object, **_kwargs: object) -> None:
        raise PersistenceUnavailable(
            f"database unavailable {created.token} "
            f"{created.session.csrf_token} {PASSWORD}"
        )

    monkeypatch.setattr(auth_module, "current_session", _fail_resolution)
    caplog.set_level(logging.WARNING)

    response = _post_logout(
        client, created.token, created.session.csrf_token
    )

    # D18: logout is never blocked; the cookie is deleted and the redirect
    # carries the fixed marker.
    assert response.status_code == 303
    assert response.headers["Location"].startswith(LOGIN_PATH)
    assert _notice_location(response) == "logout_failed"
    _assert_privacy_headers(response)
    _assert_deleted_session_cookie(response)

    # The session was never resolved, so nothing was revoked and no false
    # success (or actor-less) audit row was written.
    assert _session_row(database, created.session.id)["revoked_at"] is None
    assert _audit_rows(database) == []

    # The failure is logged without secrets.
    assert "Cierre de sesión no completado" in caplog.text
    assert "PersistenceUnavailable" in caplog.text
    assert created.token not in caplog.text
    assert created.session.csrf_token not in caplog.text
    assert PASSWORD not in caplog.text
    assert "database unavailable" not in caplog.text

    # Following the redirect (with the DB available again) shows the existing
    # operation-failed literal. Restoring the resolver also proves the cookie
    # was really removed: otherwise the login page would redirect to /interno.
    monkeypatch.setattr(
        auth_module, "current_session", original_current_session
    )
    notice_page = client.get(
        response.headers["Location"], follow_redirects=True
    )
    assert notice_page.status_code == 200
    body = notice_page.get_data(as_text=True)
    assert access_content.ACCESS_OPERATION_FAILED in body
    assert created.token not in body
    assert created.session.csrf_token not in body


# ---------------------------------------------------------------------------
# deny() 403 safe path (RF-19 / H3)
# ---------------------------------------------------------------------------


def test_generic_403_offers_a_safe_path(client, database) -> None:
    account = _create_account(database)
    created = _create_session(database, account)

    response = _post_logout(client, created.token, None)

    assert response.status_code == 403
    body = response.get_data(as_text=True)
    # The contractual body literal is unchanged; only a safe link was added.
    assert access_content.ACCESS_DENIED in body
    assert 'href="/acceso"' in body
    assert access_content.ACCESS_LOGIN_BUTTON in body
    assert access_content.ACCESS_SESSION_EXPIRED not in body
