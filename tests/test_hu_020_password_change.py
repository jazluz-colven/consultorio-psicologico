"""Forced password change tests for Spec 020 (T16).

Everything runs against a real PostgreSQL schema provided by ``app`` /
``client`` / ``database`` (``TEST_DATABASE_URL`` is mandatory; no
``skip``/``xfail`` and no database mocks). The injectable UTC clock is frozen so
the rotation instant, ``password_changed_at`` and the audit timestamp are
deterministic. ``monkeypatch`` is used only to force the audit insert or the
session rotation to fail and prove the atomic, fail-closed behaviour.

Covered: RF-13, RF-20, RNF-4, RNF-15, CL-13, D13 and TC-020-007/012/023. The
route lives in the ``auth`` blueprint, outside the protected blueprint, so the
``must_change_password`` mark cannot create a ``303 /cambio-obligatorio`` loop
(N3).
"""

import logging
import re
from datetime import UTC, datetime, timedelta
from http.cookies import SimpleCookie

import pytest

from consultorio.content import access_content
from consultorio.persistence import access_repository as repository
from consultorio.services import (
    access_service,
    access_time,
    audit_service,
    password_service,
    session_service,
)
from consultorio.services.session_service import SESSION_COOKIE_NAME

FIXED = datetime(2026, 11, 18, 10, 0, 0, tzinfo=UTC)
ABSOLUTE_SECONDS = 28800
IDLE_SECONDS = 1800
USERNAME = "psicologa"
INITIAL_PASSWORD = "TemporalInicial-2026"
NEW_PASSWORD = "ClaveNuevaSegura-2026"
OTHER_PASSWORD = "ClaveOtraSegura-2026"
CHANGE_PATH = "/cambio-obligatorio"
INTERNAL_PATH = "/interno"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _create_account(
    database,
    *,
    username: str = USERNAME,
    password: str = INITIAL_PASSWORD,
    must_change_password: bool = True,
):
    return repository.insert_account(
        username,
        "psychologist",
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


def _get_form(client, token: str | None, *, at: datetime = FIXED):
    if token is not None:
        client.set_cookie(SESSION_COOKIE_NAME, token)
    with access_time.freeze(at):
        return client.get(CHANGE_PATH)


def _post_change(
    client,
    token: str | None,
    csrf_token: str | None,
    *,
    current: str = INITIAL_PASSWORD,
    new: str = NEW_PASSWORD,
    repeat: str = NEW_PASSWORD,
    at: datetime = FIXED,
):
    if token is not None:
        client.set_cookie(SESSION_COOKIE_NAME, token)
    data = {
        "current_password": current,
        "new_password": new,
        "repeat_password": repeat,
    }
    if csrf_token is not None:
        data["csrf_token"] = csrf_token
    with access_time.freeze(at):
        return client.post(CHANGE_PATH, data=data)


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


def _messages_region(body: str) -> str:
    """Return only the ``access__messages`` block, not the always-visible policy.

    The policy list always renders the three policy literals, so an assertion
    over the whole page would pass even without an error. Every error test reads
    this block instead, which proves the message is actually surfaced.
    """
    match = re.search(
        r'<div class="access__messages"[^>]*>(.*?)</div>',
        body,
        re.DOTALL,
    )
    assert match is not None, "the change form must render the messages block"
    return match.group(1)


def _assert_error_message(body: str, message: str) -> None:
    assert message in _messages_region(body)


def _assert_single_failure_audit(database, account) -> None:
    rows = _audit_rows(database)
    assert len(rows) == 1
    row = rows[0]
    assert row["action"] == "password_change"
    assert row["result"] == "failure"
    assert row["reason"] == "validation_error"
    assert row["actor_username"] == account.username
    assert row["actor_account_id"] == account.id
    assert INITIAL_PASSWORD not in str(row)
    assert NEW_PASSWORD not in str(row)


# ---------------------------------------------------------------------------
# GET /cambio-obligatorio — session and mark gate
# ---------------------------------------------------------------------------


def test_get_without_session_returns_401_without_audit(client, database) -> None:
    response = _get_form(client, None)

    assert response.status_code == 401
    body = response.get_data(as_text=True)
    assert access_content.ACCESS_SESSION_EXPIRED in body
    assert "/acceso" in body
    _assert_privacy_headers(response)
    assert _audit_rows(database) == []


def test_get_without_mark_redirects_to_internal(
    client, database
) -> None:
    account = _create_account(database, must_change_password=False)
    created = _create_session(database, account)

    response = _get_form(client, created.token)

    assert response.status_code == 303
    assert response.headers["Location"] == INTERNAL_PATH
    _assert_privacy_headers(response)
    assert _audit_rows(database) == []


def test_get_with_mark_renders_form_notice_and_policy(
    client, database
) -> None:
    account = _create_account(database)
    created = _create_session(database, account)

    response = _get_form(client, created.token)

    assert response.status_code == 200
    body = response.get_data(as_text=True)

    # Contractual copy and form structure.
    assert access_content.ACCESS_PASSWORD_CHANGE_TITLE in body
    assert access_content.ACCESS_PASSWORD_CHANGE_NOTICE in body
    assert access_content.ACCESS_LABEL_CURRENT_PASSWORD in body
    assert access_content.ACCESS_LABEL_NEW_PASSWORD in body
    assert access_content.ACCESS_LABEL_REPEAT_PASSWORD in body
    assert access_content.ACCESS_PASSWORD_CHANGE_BUTTON in body
    assert 'method="post"' in body
    assert 'action="/cambio-obligatorio"' in body
    assert 'name="csrf_token"' in body
    assert f'value="{created.session.csrf_token}"' in body
    assert 'autocomplete="current-password"' in body
    assert body.count('autocomplete="new-password"') == 2

    # The three approved policy literals are visible; no new copy is invented.
    assert access_content.ACCESS_PASSWORD_TOO_SHORT in body
    assert access_content.ACCESS_PASSWORD_SAME_AS_USERNAME in body
    assert access_content.ACCESS_PASSWORD_SAME_AS_INITIAL in body

    _assert_privacy_headers(response)
    # A GET never creates a session or writes audit rows.
    assert _audit_rows(database) == []


# ---------------------------------------------------------------------------
# POST /cambio-obligatorio — success rotates the session (TC-020-012)
# ---------------------------------------------------------------------------


def test_valid_change_updates_password_rotates_session_and_audits(
    client, database
) -> None:
    account = _create_account(database)
    created = _create_session(database, account)

    response = _post_change(
        client, created.token, created.session.csrf_token
    )

    assert response.status_code == 303
    assert response.headers["Location"] == INTERNAL_PATH
    _assert_privacy_headers(response)

    cookie = _cookie_from_response(response, SESSION_COOKIE_NAME)
    assert cookie is not None
    assert bool(cookie["httponly"])
    assert cookie["samesite"].lower() == "lax"
    assert not bool(cookie["secure"])  # TestConfig keeps HTTP local
    assert cookie["path"] == "/"
    assert not cookie["domain"]
    assert not cookie["max-age"]
    assert cookie.value != created.token

    stored = repository.get_by_id(account.id, database)
    assert stored is not None
    assert stored.must_change_password is False
    assert stored.password_changed_at == FIXED
    assert password_service.verify_password(
        NEW_PASSWORD, stored.password_hash
    )
    assert not password_service.verify_password(
        INITIAL_PASSWORD, stored.password_hash
    )

    # TC-020-012: the previous token stops validating, the new one works.
    assert _validate(created.token, database) is None
    context = _validate(cookie.value, database)
    assert context is not None
    assert context.account.id == account.id

    # Same session row, new token hash and CSRF token.
    row = _session_row(database, created.session.id)
    assert row["token_hash"] == session_service.hash_token(cookie.value)
    assert row["token_hash"] != created.session.token_hash
    assert row["csrf_token"] != created.session.csrf_token
    assert row["revoked_at"] is None

    rows = _audit_rows(database)
    assert len(rows) == 1
    assert rows[0]["action"] == "password_change"
    assert rows[0]["result"] == "success"
    assert rows[0]["reason"] is None
    assert rows[0]["actor_username"] == USERNAME
    assert rows[0]["actor_account_id"] == account.id
    assert NEW_PASSWORD not in str(rows[0])
    assert stored.password_hash not in str(rows[0])


# ---------------------------------------------------------------------------
# POST /cambio-obligatorio — every validation rule, all shown at once
# ---------------------------------------------------------------------------


def test_mismatched_confirmation_changes_nothing(
    client, database
) -> None:
    account = _create_account(database)
    created = _create_session(database, account)
    before = repository.get_by_id(account.id, database)

    response = _post_change(
        client,
        created.token,
        created.session.csrf_token,
        repeat=OTHER_PASSWORD,
    )

    assert response.status_code == 400
    body = response.get_data(as_text=True)
    _assert_error_message(body, access_content.ACCESS_PASSWORD_MISMATCH)
    assert 'role="alert"' in body
    _assert_privacy_headers(response)

    assert repository.get_by_id(account.id, database) == before
    assert _validate(created.token, database) is not None
    _assert_single_failure_audit(database, account)


def test_short_new_password_is_rejected(client, database) -> None:
    account = _create_account(database)
    created = _create_session(database, account)
    before = repository.get_by_id(account.id, database)

    response = _post_change(
        client,
        created.token,
        created.session.csrf_token,
        new="corta",
        repeat="corta",
    )

    assert response.status_code == 400
    _assert_error_message(
        response.get_data(as_text=True),
        access_content.ACCESS_PASSWORD_TOO_SHORT,
    )
    assert repository.get_by_id(account.id, database) == before
    _assert_single_failure_audit(database, account)


def test_new_password_equal_to_username_is_rejected(
    client, database
) -> None:
    long_username = "psicologa_carolina"
    account = _create_account(database, username=long_username)
    created = _create_session(database, account)

    response = _post_change(
        client,
        created.token,
        created.session.csrf_token,
        new=long_username,
        repeat=long_username,
    )

    assert response.status_code == 400
    body = response.get_data(as_text=True)
    messages = _messages_region(body)
    assert access_content.ACCESS_PASSWORD_SAME_AS_USERNAME in messages
    # The username is long enough, so only the username rule applies.
    assert access_content.ACCESS_PASSWORD_TOO_SHORT not in messages
    _assert_single_failure_audit(database, account)


def test_new_password_equal_to_initial_is_rejected(
    client, database
) -> None:
    account = _create_account(database)
    created = _create_session(database, account)

    response = _post_change(
        client,
        created.token,
        created.session.csrf_token,
        new=INITIAL_PASSWORD,
        repeat=INITIAL_PASSWORD,
    )

    assert response.status_code == 400
    _assert_error_message(
        response.get_data(as_text=True),
        access_content.ACCESS_PASSWORD_SAME_AS_INITIAL,
    )
    _assert_single_failure_audit(database, account)


def test_wrong_current_password_is_rejected(client, database) -> None:
    account = _create_account(database)
    created = _create_session(database, account)
    before = repository.get_by_id(account.id, database)

    response = _post_change(
        client,
        created.token,
        created.session.csrf_token,
        current=OTHER_PASSWORD,
    )

    assert response.status_code == 400
    _assert_error_message(
        response.get_data(as_text=True),
        access_content.ACCESS_INVALID_CREDENTIALS,
    )
    assert repository.get_by_id(account.id, database) == before
    _assert_single_failure_audit(database, account)


def test_all_violations_are_shown_at_once(client, database) -> None:
    account = _create_account(database)
    created = _create_session(database, account)

    response = _post_change(
        client,
        created.token,
        created.session.csrf_token,
        current=OTHER_PASSWORD,
        new="corta",
        repeat=OTHER_PASSWORD,
    )

    assert response.status_code == 400
    messages = _messages_region(response.get_data(as_text=True))
    # Wrong current password, mismatched confirmation and short password.
    assert access_content.ACCESS_INVALID_CREDENTIALS in messages
    assert access_content.ACCESS_PASSWORD_MISMATCH in messages
    assert access_content.ACCESS_PASSWORD_TOO_SHORT in messages
    _assert_single_failure_audit(database, account)


# ---------------------------------------------------------------------------
# POST /cambio-obligatorio — CSRF, session and mark gates
# ---------------------------------------------------------------------------


def test_post_without_csrf_returns_403_and_audits(
    client, database
) -> None:
    account = _create_account(database)
    created = _create_session(database, account)
    before = repository.get_by_id(account.id, database)

    response = _post_change(client, created.token, None)

    assert response.status_code == 403
    assert access_content.ACCESS_DENIED in response.get_data(as_text=True)
    _assert_privacy_headers(response)
    assert _cookie_from_response(response, SESSION_COOKIE_NAME) is None

    assert repository.get_by_id(account.id, database) == before
    assert _validate(created.token, database) is not None

    rows = _audit_rows(database)
    assert len(rows) == 1
    assert rows[0]["action"] == "access_denied"
    assert rows[0]["result"] == "denied"
    assert rows[0]["reason"] == "csrf_invalid"
    assert rows[0]["actor_username"] == USERNAME
    assert rows[0]["actor_account_id"] == account.id


def test_post_with_foreign_csrf_returns_403_and_audits(
    client, database
) -> None:
    account = _create_account(database)
    created = _create_session(database, account)

    other = _create_account(database, username="admin", password=OTHER_PASSWORD)
    other_session = _create_session(database, other)

    response = _post_change(
        client,
        created.token,
        other_session.session.csrf_token,
    )

    assert response.status_code == 403
    _assert_privacy_headers(response)
    rows = _audit_rows(database)
    assert len(rows) == 1
    assert rows[0]["action"] == "access_denied"
    assert rows[0]["reason"] == "csrf_invalid"
    assert rows[0]["actor_account_id"] == account.id


def test_post_without_mark_redirects_without_effects(
    client, database
) -> None:
    account = _create_account(database, must_change_password=False)
    created = _create_session(database, account)
    before = repository.get_by_id(account.id, database)

    response = _post_change(
        client, created.token, created.session.csrf_token
    )

    assert response.status_code == 303
    assert response.headers["Location"] == INTERNAL_PATH
    _assert_privacy_headers(response)
    assert repository.get_by_id(account.id, database) == before
    assert _audit_rows(database) == []


def test_post_without_session_returns_401(client, database) -> None:
    response = _post_change(client, None, None)

    assert response.status_code == 401
    assert access_content.ACCESS_SESSION_EXPIRED in response.get_data(
        as_text=True
    )
    _assert_privacy_headers(response)
    assert _audit_rows(database) == []


def test_post_with_expired_session_returns_401(client, database) -> None:
    account = _create_account(database)
    created = _create_session(
        database,
        account,
        now=FIXED - timedelta(minutes=5),
        absolute_seconds=60,
    )

    response = _post_change(
        client, created.token, created.session.csrf_token
    )

    assert response.status_code == 401
    assert access_content.ACCESS_SESSION_EXPIRED in response.get_data(
        as_text=True
    )
    _assert_privacy_headers(response)
    assert _audit_rows(database) == []


# ---------------------------------------------------------------------------
# Fail-closed atomicity (RF-22)
# ---------------------------------------------------------------------------


def test_audit_failure_rolls_back_password_and_rotation(
    client, database, monkeypatch, caplog
) -> None:
    account = _create_account(database)
    created = _create_session(database, account)
    before = repository.get_by_id(account.id, database)

    def _fail_audit(*_args: object, **_kwargs: object) -> int:
        raise RuntimeError(f"audit unavailable for {INITIAL_PASSWORD} {NEW_PASSWORD}")

    monkeypatch.setattr(
        audit_service, "write_in_transaction", _fail_audit
    )
    caplog.set_level(logging.WARNING)

    response = _post_change(
        client, created.token, created.session.csrf_token
    )

    assert response.status_code == 503
    assert access_content.ACCESS_OPERATION_FAILED in response.get_data(
        as_text=True
    )
    _assert_privacy_headers(response)
    assert _cookie_from_response(response, SESSION_COOKIE_NAME) is None

    # The password update, the flag and the rotation were rolled back together.
    assert repository.get_by_id(account.id, database) == before
    assert _validate(created.token, database) is not None
    assert _audit_rows(database) == []

    # Only the translated domain class name is logged; never a secret.
    assert "AuditUnavailable" in caplog.text
    assert "RuntimeError" not in caplog.text
    assert "audit unavailable" not in caplog.text
    assert INITIAL_PASSWORD not in caplog.text
    assert NEW_PASSWORD not in caplog.text


def test_rotation_failure_rolls_back_password_update(
    client, database, monkeypatch
) -> None:
    account = _create_account(database)
    created = _create_session(database, account)
    before = repository.get_by_id(account.id, database)

    monkeypatch.setattr(
        access_service, "rotate_in_transaction", lambda *_a, **_k: None
    )

    response = _post_change(
        client, created.token, created.session.csrf_token
    )

    assert response.status_code == 401
    assert access_content.ACCESS_SESSION_EXPIRED in response.get_data(
        as_text=True
    )
    _assert_privacy_headers(response)
    assert repository.get_by_id(account.id, database) == before
    assert _validate(created.token, database) is not None
    assert _audit_rows(database) == []


def test_validation_failure_audit_outage_returns_503(
    client, database, monkeypatch
) -> None:
    account = _create_account(database)
    created = _create_session(database, account)
    before = repository.get_by_id(account.id, database)

    def _fail_write(*_args: object, **_kwargs: object) -> int:
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(audit_service, "write", _fail_write)

    response = _post_change(
        client,
        created.token,
        created.session.csrf_token,
        repeat=OTHER_PASSWORD,
    )

    assert response.status_code == 503
    assert access_content.ACCESS_OPERATION_FAILED in response.get_data(
        as_text=True
    )
    _assert_privacy_headers(response)
    assert repository.get_by_id(account.id, database) == before
    assert _audit_rows(database) == []


# ---------------------------------------------------------------------------
# RNF-7 — no secret reaches the page or the audit row
# ---------------------------------------------------------------------------


def test_rendered_form_never_echoes_passwords(client, database) -> None:
    account = _create_account(database)
    created = _create_session(database, account)

    response = _post_change(
        client,
        created.token,
        created.session.csrf_token,
        repeat=OTHER_PASSWORD,
    )

    body = response.get_data(as_text=True)
    assert INITIAL_PASSWORD not in body
    assert NEW_PASSWORD not in body
    assert OTHER_PASSWORD not in body
    assert created.session.csrf_token in body
