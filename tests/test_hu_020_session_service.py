"""Session service tests for Spec 020 (T9).

Everything runs against a real PostgreSQL schema provided by ``pg_target``
(``TEST_DATABASE_URL`` is mandatory; no ``skip``/``xfail`` and no database
mocks). The clock is frozen with ``access_time.freeze()`` so expirations are
deterministic.

Covers TC-020-008 (valid token resolves account + role + must-change and
refreshes ``last_seen_at``), TC-020-009 (idle expiry at 30 min), TC-020-010
(absolute expiry at 8 h with recent activity), TC-020-011 (revoked session and
hash ≠ cookie token), RNF-4 and RNF-7.
"""

import hashlib
import re
from datetime import datetime, timedelta, timezone

import pytest

from consultorio.persistence import access_repository as repository
from consultorio.persistence.access_repository import Account
from consultorio.persistence.database import Database, DatabaseTarget
from consultorio.services import access_time, session_service
from consultorio.services.session_service import (
    SESSION_COOKIE_NAME,
    CreatedSession,
    SessionContext,
    hash_token,
)

IDLE_SECONDS = 1800
ABSOLUTE_SECONDS = 28800
FIXED = datetime(2026, 11, 18, 10, 0, 0, tzinfo=timezone.utc)


@pytest.fixture()
def pg_database(pg_target: DatabaseTarget) -> Database:
    database = Database(pg_target)
    database.ensure_schema()
    return database


def _create_account(
    database: Database,
    username: str = "psicologa",
    role: str = "psychologist",
    *,
    must_change_password: bool = True,
) -> Account:
    return repository.insert_account(
        username,
        role,
        "hash",
        database,
        must_change_password=must_change_password,
    )


def _create_session(
    database: Database,
    account: Account,
    *,
    at: datetime = FIXED,
) -> CreatedSession:
    with access_time.freeze(at):
        return session_service.create(
            account,
            database,
            absolute_seconds=ABSOLUTE_SECONDS,
        )


def _validate(
    token: str | None,
    database: Database,
    *,
    at: datetime,
    idle_seconds: int = IDLE_SECONDS,
) -> SessionContext | None:
    with access_time.freeze(at):
        return session_service.validate(
            token,
            database,
            idle_seconds=idle_seconds,
        )


def _stored_session(database: Database, session_id: int) -> dict:
    with database.connection() as connection:
        return connection.execute(
            """
            SELECT token_hash, account_id, csrf_token, created_at,
                   last_seen_at, absolute_expires_at, revoked_at
              FROM sessions
             WHERE id = %s
            """,
            (session_id,),
        ).fetchone()


def _count_sessions(database: Database) -> int:
    with database.connection() as connection:
        row = connection.execute(
            "SELECT count(*) AS total FROM sessions"
        ).fetchone()
    return int(row["total"])


# ---------------------------------------------------------------------------
# Contract constants and hashing
# ---------------------------------------------------------------------------


def test_session_cookie_name_is_the_contract_value() -> None:
    assert SESSION_COOKIE_NAME == "consultorio_session"


def test_hash_token_is_sha256_hex() -> None:
    # Known SHA-256 vector for "abc".
    assert hash_token("abc") == (
        "ba7816bf8f01cfea414140de5dae2223"
        "b00361a396177a9cb410ff61f20015ad"
    )
    digest = hash_token("opaque-token")
    assert re.fullmatch(r"[0-9a-f]{64}", digest) is not None
    assert digest == hashlib.sha256(b"opaque-token").hexdigest()


# ---------------------------------------------------------------------------
# TC-020-008 — valid token resolves session, account, role and must-change
# ---------------------------------------------------------------------------


def test_valid_token_resolves_account_role_and_refreshes_last_seen(
    pg_database: Database,
) -> None:
    administrator = _create_account(
        pg_database,
        "admin",
        "administrator",
        must_change_password=False,
    )
    psychologist = _create_account(pg_database, "psicologa", "psychologist")

    admin_session = _create_session(pg_database, administrator)
    psychologist_session = _create_session(pg_database, psychologist)

    later = FIXED + timedelta(seconds=300)
    admin_context = _validate(admin_session.token, pg_database, at=later)
    psychologist_context = _validate(
        psychologist_session.token, pg_database, at=later
    )

    assert isinstance(admin_context, SessionContext)
    assert isinstance(psychologist_context, SessionContext)

    assert admin_context.account.id == administrator.id
    assert admin_context.account.role == "administrator"
    assert admin_context.account.must_change_password is False
    assert psychologist_context.account.id == psychologist.id
    assert psychologist_context.account.role == "psychologist"
    assert psychologist_context.account.must_change_password is True

    for created, context in (
        (admin_session, admin_context),
        (psychologist_session, psychologist_context),
    ):
        assert context.session.id == created.session.id
        assert context.session.account_id == created.session.account_id
        assert context.session.account_id == context.account.id
        assert context.session.created_at == FIXED
        assert context.session.last_seen_at == later
        assert context.session.absolute_expires_at == (
            FIXED + timedelta(seconds=ABSOLUTE_SECONDS)
        )
        assert _stored_session(pg_database, created.session.id)[
            "last_seen_at"
        ] == later


# ---------------------------------------------------------------------------
# TC-020-009 — idle expiry: 1800 s still valid, 1801 s rejected, no write
# ---------------------------------------------------------------------------


def test_idle_expiry_boundary_is_strictly_greater_than_the_limit(
    pg_database: Database,
) -> None:
    account = _create_account(pg_database)

    exact = _create_session(pg_database, account)
    exact_context = _validate(
        exact.token, pg_database, at=FIXED + timedelta(seconds=IDLE_SECONDS)
    )

    assert exact_context is not None
    assert exact_context.session.last_seen_at == (
        FIXED + timedelta(seconds=IDLE_SECONDS)
    )
    assert _stored_session(pg_database, exact.session.id)[
        "last_seen_at"
    ] == FIXED + timedelta(seconds=IDLE_SECONDS)

    expired = _create_session(pg_database, account)
    assert (
        _validate(
            expired.token,
            pg_database,
            at=FIXED + timedelta(seconds=IDLE_SECONDS + 1),
        )
        is None
    )
    # A rejected validation never refreshes the idle clock.
    assert _stored_session(pg_database, expired.session.id)[
        "last_seen_at"
    ] == FIXED


# ---------------------------------------------------------------------------
# TC-020-010 — absolute expiry at 8 h even with recent activity, no touch
# ---------------------------------------------------------------------------


def test_absolute_expiry_rejects_even_with_recent_activity(
    pg_database: Database,
) -> None:
    account = _create_account(pg_database)
    created = _create_session(pg_database, account)

    # Keep the session active every 30 minutes: at T0+28800 the idle window is
    # exactly 1800 s (allowed), so only the absolute limit can reject it.
    for step in range(1, 16):
        context = _validate(
            created.token,
            pg_database,
            at=FIXED + timedelta(seconds=IDLE_SECONDS * step),
        )
        assert context is not None

    last_touch = FIXED + timedelta(seconds=IDLE_SECONDS * 15)
    assert _stored_session(pg_database, created.session.id)[
        "last_seen_at"
    ] == last_touch

    assert (
        _validate(
            created.token,
            pg_database,
            at=FIXED + timedelta(seconds=ABSOLUTE_SECONDS),
        )
        is None
    )
    # No touch happened on the absolute-expiry rejection.
    assert _stored_session(pg_database, created.session.id)[
        "last_seen_at"
    ] == last_touch


# ---------------------------------------------------------------------------
# TC-020-011 — revoked session does not validate; hash ≠ cookie token
# ---------------------------------------------------------------------------


def test_revoked_session_is_rejected_and_cookie_token_is_not_stored(
    pg_database: Database,
) -> None:
    account = _create_account(pg_database)
    created = _create_session(pg_database, account)

    expected_hash = hashlib.sha256(
        created.token.encode("utf-8")
    ).hexdigest()
    assert re.fullmatch(r"[0-9a-f]{64}", expected_hash) is not None
    assert created.session.token_hash == expected_hash
    assert created.session.token_hash != created.token

    stored = _stored_session(pg_database, created.session.id)
    assert stored["token_hash"] == expected_hash
    assert stored["token_hash"] != created.token
    assert created.token not in stored["token_hash"]
    assert created.token not in stored["csrf_token"]

    revoked_at = FIXED + timedelta(minutes=5)
    with pg_database.transaction() as connection:
        connection.execute(
            "UPDATE sessions SET revoked_at = %s WHERE id = %s",
            (revoked_at, created.session.id),
        )

    assert (
        _validate(
            created.token, pg_database, at=FIXED + timedelta(minutes=6)
        )
        is None
    )
    assert _stored_session(pg_database, created.session.id)[
        "last_seen_at"
    ] == FIXED


# ---------------------------------------------------------------------------
# Missing/empty/unknown tokens return None without writing
# ---------------------------------------------------------------------------


def test_missing_empty_and_unknown_tokens_return_none_without_writes(
    pg_database: Database,
) -> None:
    account = _create_account(pg_database)
    created = _create_session(pg_database, account)

    later = FIXED + timedelta(minutes=1)
    for candidate in (None, "", "unknown-token"):
        assert _validate(candidate, pg_database, at=later) is None

    assert _stored_session(pg_database, created.session.id)[
        "last_seen_at"
    ] == FIXED
    assert _count_sessions(pg_database) == 1


# ---------------------------------------------------------------------------
# create — persisted values, clear token excluded from storage
# ---------------------------------------------------------------------------


def test_create_persists_expected_values_and_hides_the_clear_token(
    pg_database: Database,
) -> None:
    account = _create_account(pg_database)
    created = _create_session(pg_database, account)

    stored = _stored_session(pg_database, created.session.id)

    assert stored["account_id"] == account.id
    assert stored["created_at"] == FIXED
    assert stored["last_seen_at"] == FIXED
    assert stored["absolute_expires_at"] == (
        FIXED + timedelta(seconds=ABSOLUTE_SECONDS)
    )
    assert stored["revoked_at"] is None
    assert stored["csrf_token"] == created.session.csrf_token
    assert stored["csrf_token"] != ""
    assert stored["token_hash"] == hash_token(created.token)
    assert created.token not in stored["token_hash"]
    assert created.token not in stored["csrf_token"]
    assert created.token != created.session.csrf_token


# ---------------------------------------------------------------------------
# RNF-4 — two creations never reuse tokens or hashes
# ---------------------------------------------------------------------------


def test_two_creations_generate_distinct_tokens_hashes_and_csrf(
    pg_database: Database,
) -> None:
    account = _create_account(pg_database)
    first = _create_session(pg_database, account)
    second = _create_session(pg_database, account)

    assert first.token != second.token
    assert first.session.token_hash != second.session.token_hash
    assert first.session.csrf_token != second.session.csrf_token
    assert first.session.id != second.session.id
    assert _count_sessions(pg_database) == 2

    stored_first = _stored_session(pg_database, first.session.id)
    stored_second = _stored_session(pg_database, second.session.id)
    assert stored_first["token_hash"] == hash_token(first.token)
    assert stored_second["token_hash"] == hash_token(second.token)


# ---------------------------------------------------------------------------
# RNF-7 — no token, hash or CSRF in repr/str
# ---------------------------------------------------------------------------


def test_reprs_hide_tokens_hashes_and_csrf(pg_database: Database) -> None:
    account = _create_account(pg_database)
    created = _create_session(pg_database, account)
    context = _validate(
        created.token, pg_database, at=FIXED + timedelta(minutes=1)
    )
    assert context is not None

    rendered = (
        repr(created)
        + str(created)
        + repr(context)
        + str(context)
        + repr(context.session)
        + repr(context.account)
    )

    for secret in (
        created.token,
        created.session.token_hash,
        created.session.csrf_token,
        account.password_hash,
    ):
        assert secret not in rendered

    for forbidden in (
        "token_hash",
        "csrf_token",
        "password_hash",
    ):
        assert forbidden not in repr(created.session)
        assert forbidden not in repr(context.session)
        assert forbidden not in repr(context.account)
    assert "token=" not in repr(created)


# ---------------------------------------------------------------------------
# The service accepts a DatabaseTarget directly
# ---------------------------------------------------------------------------


def test_service_accepts_database_target_directly(
    pg_target: DatabaseTarget,
) -> None:
    account = repository.insert_account(
        "psicologa", "psychologist", "hash", pg_target
    )

    with access_time.freeze(FIXED):
        created = session_service.create(
            account, pg_target, absolute_seconds=ABSOLUTE_SECONDS
        )

    with access_time.freeze(FIXED + timedelta(seconds=60)):
        context = session_service.validate(
            created.token,
            pg_target,
            idle_seconds=IDLE_SECONDS,
        )

    assert context is not None
    assert context.account.id == account.id
    assert context.session.last_seen_at == FIXED + timedelta(seconds=60)
