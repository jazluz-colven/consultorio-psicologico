"""Session repository tests for Spec 020 (T9).

Covers the session slice of ``persistence/access_repository.py`` against a real
PostgreSQL schema provided by ``pg_target`` (``TEST_DATABASE_URL`` is mandatory;
no ``skip``/``xfail`` and no database mocks):

* ``insert_session`` / ``insert_session_in_transaction`` persist the SHA-256
  hash, the account, the CSRF token and the three timestamps (RF-4, RNF-7).
* ``find_by_token_hash`` reads by hash only and returns ``None`` when unknown.
* ``touch`` refreshes ``last_seen_at`` for active, non-expired sessions and
  returns ``False`` for unknown, revoked or absolutely expired ones without a
  write (RF-5, TC-020-009/010/011).
* A duplicate ``token_hash`` is rejected by PostgreSQL and the error is not
  translated (TC-020-005).
"""

import re
from datetime import datetime, timedelta, timezone

import psycopg.errors as pg_errors
import pytest

from consultorio.persistence import access_repository as repository
from consultorio.persistence.access_repository import Account, Session
from consultorio.persistence.database import Database, DatabaseTarget

CREATED_AT = datetime(2026, 11, 18, 10, 0, 0, tzinfo=timezone.utc)
ABSOLUTE_SECONDS = 28800


@pytest.fixture()
def pg_database(pg_target: DatabaseTarget) -> Database:
    database = Database(pg_target)
    database.ensure_schema()
    return database


def _create_account(
    database: Database,
    username: str = "admin",
    role: str = "administrator",
) -> Account:
    return repository.insert_account(username, role, "hash", database)


def _insert_session(
    database: Database,
    account: Account,
    *,
    token_hash: str = "a" * 64,
    csrf_token: str = "csrf-token-1",
    created_at: datetime = CREATED_AT,
) -> Session:
    return repository.insert_session(
        token_hash,
        account.id,
        csrf_token,
        database,
        created_at=created_at,
        last_seen_at=created_at,
        absolute_expires_at=created_at + timedelta(seconds=ABSOLUTE_SECONDS),
    )


def _stored_session(database: Database, session_id: int) -> dict:
    with database.connection() as connection:
        return connection.execute(
            """
            SELECT id, token_hash, account_id, csrf_token, created_at,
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
# insert_session — full row, active by default and readable by token hash
# ---------------------------------------------------------------------------


def test_insert_session_persists_every_column(pg_database: Database) -> None:
    account = _create_account(pg_database)
    session = _insert_session(pg_database, account)

    assert isinstance(session, Session)
    assert session.id >= 1
    assert session.token_hash == "a" * 64
    assert session.account_id == account.id
    assert session.csrf_token == "csrf-token-1"
    assert session.created_at == CREATED_AT
    assert session.last_seen_at == CREATED_AT
    assert session.absolute_expires_at == CREATED_AT + timedelta(
        seconds=ABSOLUTE_SECONDS
    )
    assert session.revoked_at is None

    stored = _stored_session(pg_database, session.id)
    assert stored["token_hash"] == session.token_hash
    assert stored["account_id"] == session.account_id
    assert stored["csrf_token"] == session.csrf_token
    assert stored["created_at"] == CREATED_AT
    assert stored["last_seen_at"] == CREATED_AT
    assert stored["absolute_expires_at"] == session.absolute_expires_at
    assert stored["revoked_at"] is None
    assert _count_sessions(pg_database) == 1


def test_find_by_token_hash_returns_the_session(
    pg_database: Database,
) -> None:
    account = _create_account(pg_database)
    created = _insert_session(pg_database, account)

    found = repository.find_by_token_hash(created.token_hash, pg_database)

    assert found == created
    assert found is not None
    assert found.revoked_at is None


def test_find_by_token_hash_unknown_returns_none(
    pg_database: Database,
) -> None:
    assert repository.find_by_token_hash("b" * 64, pg_database) is None
    assert _count_sessions(pg_database) == 0


# ---------------------------------------------------------------------------
# touch — one write for active sessions, no write otherwise
# ---------------------------------------------------------------------------


def test_touch_updates_last_seen_at_for_an_active_session(
    pg_database: Database,
) -> None:
    account = _create_account(pg_database)
    created = _insert_session(pg_database, account)
    seen_at = CREATED_AT + timedelta(minutes=10)

    assert repository.touch(created.id, seen_at, pg_database) is True

    updated = repository.find_by_token_hash(created.token_hash, pg_database)
    assert updated is not None
    assert updated.last_seen_at == seen_at
    assert updated.created_at == created.created_at
    assert updated.absolute_expires_at == created.absolute_expires_at
    assert _stored_session(pg_database, created.id)["last_seen_at"] == seen_at


def test_touch_unknown_session_returns_false(
    pg_database: Database,
) -> None:
    assert (
        repository.touch(999999, CREATED_AT + timedelta(minutes=1), pg_database)
        is False
    )
    assert _count_sessions(pg_database) == 0


def test_touch_revoked_session_returns_false_without_a_write(
    pg_database: Database,
) -> None:
    account = _create_account(pg_database)
    created = _insert_session(pg_database, account)
    revoked_at = CREATED_AT + timedelta(minutes=5)
    with pg_database.transaction() as connection:
        connection.execute(
            "UPDATE sessions SET revoked_at = %s WHERE id = %s",
            (revoked_at, created.id),
        )
    seen_at = CREATED_AT + timedelta(minutes=10)

    assert repository.touch(created.id, seen_at, pg_database) is False

    stored = _stored_session(pg_database, created.id)
    assert stored["last_seen_at"] == CREATED_AT
    assert stored["revoked_at"] == revoked_at


def test_touch_rejects_absolute_expiry_instant_and_updates_just_before(
    pg_database: Database,
) -> None:
    account = _create_account(pg_database)
    created = _insert_session(pg_database, account)
    expires_at = created.absolute_expires_at

    just_before = expires_at - timedelta(seconds=1)
    assert repository.touch(created.id, just_before, pg_database) is True
    assert (
        _stored_session(pg_database, created.id)["last_seen_at"]
        == just_before
    )

    # At the exact expiry instant the session is no longer refreshed.
    assert repository.touch(created.id, expires_at, pg_database) is False
    stored = _stored_session(pg_database, created.id)
    assert stored["last_seen_at"] == just_before
    assert stored["absolute_expires_at"] == expires_at


# ---------------------------------------------------------------------------
# TC-020-005 — duplicate token hash is rejected by PostgreSQL, untranslated
# ---------------------------------------------------------------------------


def test_duplicate_token_hash_raises_unique_violation(
    pg_database: Database,
) -> None:
    account = _create_account(pg_database)
    _insert_session(pg_database, account, token_hash="c" * 64)

    with pytest.raises(pg_errors.UniqueViolation) as excinfo:
        _insert_session(pg_database, account, token_hash="c" * 64)

    assert excinfo.value.diag.constraint_name == "sessions_token_hash_key"
    assert _count_sessions(pg_database) == 1


# ---------------------------------------------------------------------------
# RNF-7 — the stored hash and CSRF token never appear in repr/str
# ---------------------------------------------------------------------------


def test_session_repr_hides_token_hash_and_csrf_token(
    pg_database: Database,
) -> None:
    account = _create_account(pg_database)
    created = _insert_session(
        pg_database, account, token_hash="d" * 64, csrf_token="csrf-secret"
    )

    rendered = repr(created) + str(created)

    assert "d" * 64 not in rendered
    assert "csrf-secret" not in rendered
    assert "token_hash" not in rendered
    assert "csrf_token" not in rendered
    # Non-secret fields stay visible for diagnostics.
    assert str(created.id) in repr(created)


# ---------------------------------------------------------------------------
# The repository accepts a DatabaseTarget directly
# ---------------------------------------------------------------------------


def test_repository_accepts_database_target_directly(
    pg_target: DatabaseTarget,
) -> None:
    account = repository.insert_account(
        "admin", "administrator", "hash", pg_target
    )
    created = repository.insert_session(
        "e" * 64,
        account.id,
        "csrf",
        pg_target,
        created_at=CREATED_AT,
        last_seen_at=CREATED_AT,
        absolute_expires_at=CREATED_AT + timedelta(seconds=ABSOLUTE_SECONDS),
    )

    assert re.fullmatch(r"[0-9a-f]{64}", created.token_hash) is not None
    found = repository.find_by_token_hash("e" * 64, pg_target)
    assert found == created
    assert repository.touch(
        created.id, CREATED_AT + timedelta(minutes=1), pg_target
    ) is True
