"""Session lifecycle tests for Spec 020 (T10).

Everything runs against a real PostgreSQL schema provided by ``pg_target``
(``TEST_DATABASE_URL`` is mandatory; no ``skip``/``xfail`` and no database
mocks). The clock is frozen with ``access_time.freeze()`` so rotation,
revocation and cleanup are deterministic.

Covers TC-020-012 (rotation invalidates the previous token), TC-020-011/CL-12
(revoking one session does not touch another session of the same account),
``revoke_all_for_account`` and TC-020-035 at service level (cleanup of sessions
expired/revoked more than one day ago). The opportunistic invocation after a
successful login is T14 and is out of scope here.
"""

import re
from datetime import datetime, timedelta, timezone

import pytest

from consultorio.persistence import access_repository as repository
from consultorio.persistence.access_repository import Account
from consultorio.persistence.database import Database, DatabaseTarget
from consultorio.services import access_time, session_service
from consultorio.services.session_service import CreatedSession, hash_token

IDLE_SECONDS = 1800
ABSOLUTE_SECONDS = 28800
FIXED = datetime(2026, 11, 18, 10, 0, 0, tzinfo=timezone.utc)
ONE_DAY = timedelta(days=1)


@pytest.fixture()
def pg_database(pg_target: DatabaseTarget) -> Database:
    database = Database(pg_target)
    database.ensure_schema()
    return database


def _create_account(
    database: Database,
    username: str = "psicologa",
    role: str = "psychologist",
) -> Account:
    return repository.insert_account(username, role, "hash", database)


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


def _insert_raw_session(
    database: Database,
    account: Account,
    *,
    token_hash: str,
    absolute_expires_at: datetime,
    created_at: datetime = FIXED,
    revoked_at: datetime | None = None,
):
    session = repository.insert_session(
        token_hash,
        account.id,
        f"csrf-{token_hash[:8]}",
        database,
        created_at=created_at,
        last_seen_at=created_at,
        absolute_expires_at=absolute_expires_at,
    )
    if revoked_at is not None:
        with database.transaction() as connection:
            connection.execute(
                "UPDATE sessions SET revoked_at = %s WHERE id = %s",
                (revoked_at, session.id),
            )
    return session


def _validate(
    token: str | None,
    database: Database,
    *,
    at: datetime,
) -> object:
    with access_time.freeze(at):
        return session_service.validate(
            token, database, idle_seconds=IDLE_SECONDS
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


def _session_ids(database: Database) -> set[int]:
    with database.connection() as connection:
        rows = connection.execute("SELECT id FROM sessions").fetchall()
    return {int(row["id"]) for row in rows}


# ---------------------------------------------------------------------------
# TC-020-012 — rotation invalidates the old token and keeps the session
# ---------------------------------------------------------------------------


def test_rotate_invalidates_old_token_and_validates_new(
    pg_database: Database,
) -> None:
    account = _create_account(pg_database)
    original = _create_session(pg_database, account)
    rotated_at = FIXED + timedelta(seconds=300)

    rotated = session_service.rotate(
        original.token, pg_database, now=rotated_at
    )

    assert isinstance(rotated, CreatedSession)
    assert rotated.token != original.token
    assert rotated.session.id == original.session.id
    assert rotated.session.account_id == account.id
    assert rotated.session.created_at == FIXED
    assert rotated.session.absolute_expires_at == (
        original.session.absolute_expires_at
    )
    assert rotated.session.last_seen_at == rotated_at
    assert rotated.session.token_hash == hash_token(rotated.token)
    assert rotated.session.token_hash != original.session.token_hash
    assert rotated.session.csrf_token != original.session.csrf_token

    stored = _stored_session(pg_database, original.session.id)
    assert stored["token_hash"] == hash_token(rotated.token)
    assert stored["token_hash"] != original.session.token_hash
    assert stored["csrf_token"] == rotated.session.csrf_token
    assert stored["csrf_token"] != original.session.csrf_token
    assert stored["last_seen_at"] == rotated_at
    assert stored["created_at"] == FIXED
    assert stored["absolute_expires_at"] == (
        original.session.absolute_expires_at
    )
    assert stored["revoked_at"] is None
    assert re.fullmatch(r"[0-9a-f]{64}", stored["token_hash"]) is not None

    # The previous token no longer resolves; the new one does, same session.
    later = rotated_at + timedelta(seconds=1)
    assert _validate(original.token, pg_database, at=later) is None
    context = _validate(rotated.token, pg_database, at=later)
    assert context is not None
    assert context.session.id == original.session.id
    assert context.account.id == account.id


def test_repr_of_rotated_session_does_not_expose_the_new_token(
    pg_database: Database,
) -> None:
    account = _create_account(pg_database)
    original = _create_session(pg_database, account)
    rotated = session_service.rotate(
        original.token, pg_database, now=FIXED + timedelta(minutes=1)
    )
    assert rotated is not None

    rendered = repr(rotated) + str(rotated)

    assert rotated.token not in rendered
    assert rotated.session.token_hash not in rendered
    assert rotated.session.csrf_token not in rendered
    assert "token=" not in repr(rotated)


def test_rotate_missing_empty_or_unknown_token_returns_none_without_effect(
    pg_database: Database,
) -> None:
    account = _create_account(pg_database)
    original = _create_session(pg_database, account)
    before = _stored_session(pg_database, original.session.id)
    later = FIXED + timedelta(minutes=1)

    for candidate in (None, "", "unknown-token"):
        assert (
            session_service.rotate(candidate, pg_database, now=later) is None
        )

    after = _stored_session(pg_database, original.session.id)
    assert after == before
    assert _count_sessions(pg_database) == 1


def test_rotate_revoked_session_returns_none_and_keeps_it_revoked(
    pg_database: Database,
) -> None:
    account = _create_account(pg_database)
    original = _create_session(pg_database, account)
    revoked_at = FIXED + timedelta(minutes=2)
    with pg_database.transaction() as connection:
        connection.execute(
            "UPDATE sessions SET revoked_at = %s WHERE id = %s",
            (revoked_at, original.session.id),
        )

    assert (
        session_service.rotate(
            original.token, pg_database, now=FIXED + timedelta(minutes=3)
        )
        is None
    )

    stored = _stored_session(pg_database, original.session.id)
    assert stored["token_hash"] == original.session.token_hash
    assert stored["revoked_at"] == revoked_at
    assert stored["last_seen_at"] == FIXED


def test_rotate_absolutely_expired_session_returns_none(
    pg_database: Database,
) -> None:
    account = _create_account(pg_database)
    original = _create_session(pg_database, account)
    expires_at = original.session.absolute_expires_at

    # At the exact expiry instant the session is no longer rotated.
    assert (
        session_service.rotate(original.token, pg_database, now=expires_at)
        is None
    )
    stored = _stored_session(pg_database, original.session.id)
    assert stored["token_hash"] == original.session.token_hash
    assert stored["last_seen_at"] == FIXED

    # One second before the absolute expiry it still rotates.
    rotated = session_service.rotate(
        original.token, pg_database, now=expires_at - timedelta(seconds=1)
    )
    assert rotated is not None
    assert rotated.session.id == original.session.id


def test_rotate_uses_the_injected_clock_when_now_is_omitted(
    pg_database: Database,
) -> None:
    account = _create_account(pg_database)
    original = _create_session(pg_database, account)
    rotated_at = FIXED + timedelta(minutes=5)

    with access_time.freeze(rotated_at):
        rotated = session_service.rotate(original.token, pg_database)

    assert rotated is not None
    assert rotated.session.last_seen_at == rotated_at
    assert _stored_session(pg_database, original.session.id)[
        "last_seen_at"
    ] == rotated_at


# ---------------------------------------------------------------------------
# TC-020-011 / CL-12 — revoke one session without touching the others
# ---------------------------------------------------------------------------


def test_revoke_invalidates_only_the_current_session_and_is_idempotent(
    pg_database: Database,
) -> None:
    account = _create_account(pg_database)
    other_account = _create_account(
        pg_database, "admin", "administrator"
    )
    first = _create_session(pg_database, account)
    second = _create_session(pg_database, account)
    other = _create_session(pg_database, other_account)
    revoked_at = FIXED + timedelta(minutes=3)

    assert (
        session_service.revoke(
            first.session.id, pg_database, now=revoked_at
        )
        is True
    )
    assert (
        _stored_session(pg_database, first.session.id)["revoked_at"]
        == revoked_at
    )

    later = revoked_at + timedelta(seconds=1)
    assert _validate(first.token, pg_database, at=later) is None
    # Another session of the same account keeps validating (CL-12).
    assert _validate(second.token, pg_database, at=later) is not None
    assert _validate(other.token, pg_database, at=later) is not None

    # A second revoke of the same session changes nothing.
    assert (
        session_service.revoke(
            first.session.id,
            pg_database,
            now=revoked_at + timedelta(minutes=5),
        )
        is False
    )
    assert (
        _stored_session(pg_database, first.session.id)["revoked_at"]
        == revoked_at
    )

    # Unknown ids are a no-op.
    assert (
        session_service.revoke(999999, pg_database, now=revoked_at)
        is False
    )


def test_revoke_uses_the_injected_clock_when_now_is_omitted(
    pg_database: Database,
) -> None:
    account = _create_account(pg_database)
    created = _create_session(pg_database, account)
    revoked_at = FIXED + timedelta(minutes=7)

    with access_time.freeze(revoked_at):
        assert session_service.revoke(created.session.id, pg_database) is True

    assert (
        _stored_session(pg_database, created.session.id)["revoked_at"]
        == revoked_at
    )


# ---------------------------------------------------------------------------
# revoke_all_for_account — every active session of one account only
# ---------------------------------------------------------------------------


def test_revoke_all_for_account_revokes_only_not_revoked_sessions_of_that_account(
    pg_database: Database,
) -> None:
    account = _create_account(pg_database)
    other_account = _create_account(
        pg_database, "admin", "administrator"
    )
    active_a = _create_session(pg_database, account)
    active_b = _create_session(pg_database, account)
    already_revoked = _create_session(pg_database, account)
    other_active = _create_session(pg_database, other_account)

    prior_revoked_at = FIXED + timedelta(minutes=1)
    with pg_database.transaction() as connection:
        connection.execute(
            "UPDATE sessions SET revoked_at = %s WHERE id = %s",
            (prior_revoked_at, already_revoked.session.id),
        )

    revoked_at = FIXED + timedelta(minutes=4)
    assert (
        session_service.revoke_all_for_account(
            account.id, pg_database, now=revoked_at
        )
        == 2
    )

    for session in (active_a, active_b):
        assert (
            _stored_session(pg_database, session.session.id)["revoked_at"]
            == revoked_at
        )
    # An earlier revocation instant is preserved, not rewritten.
    assert (
        _stored_session(pg_database, already_revoked.session.id)[
            "revoked_at"
        ]
        == prior_revoked_at
    )
    # Another account is untouched and still validates.
    assert (
        _stored_session(pg_database, other_active.session.id)["revoked_at"]
        is None
    )
    assert (
        _validate(
            other_active.token,
            pg_database,
            at=revoked_at + timedelta(seconds=1),
        )
        is not None
    )

    # Nothing left to revoke for that account or an unknown account.
    assert (
        session_service.revoke_all_for_account(
            account.id, pg_database, now=revoked_at
        )
        == 0
    )
    assert (
        session_service.revoke_all_for_account(
            999999, pg_database, now=revoked_at
        )
        == 0
    )


# ---------------------------------------------------------------------------
# TC-020-035 (service level) — cleanup strictly older than one day
# ---------------------------------------------------------------------------


def test_delete_expired_removes_only_rows_past_the_one_day_cutoff(
    pg_database: Database,
) -> None:
    account = _create_account(pg_database)
    now = FIXED
    cutoff = now - ONE_DAY
    future_expiry = now + timedelta(hours=8)

    long_expired = _insert_raw_session(
        pg_database,
        account,
        token_hash="1" * 64,
        absolute_expires_at=cutoff - timedelta(seconds=1),
    )
    exact_expired = _insert_raw_session(
        pg_database,
        account,
        token_hash="2" * 64,
        absolute_expires_at=cutoff,
    )
    recent_expired = _insert_raw_session(
        pg_database,
        account,
        token_hash="3" * 64,
        absolute_expires_at=cutoff + timedelta(hours=1),
    )
    active = _insert_raw_session(
        pg_database,
        account,
        token_hash="4" * 64,
        absolute_expires_at=future_expiry,
    )
    revoked_long = _insert_raw_session(
        pg_database,
        account,
        token_hash="5" * 64,
        absolute_expires_at=future_expiry,
        revoked_at=cutoff - timedelta(seconds=1),
    )
    revoked_exact = _insert_raw_session(
        pg_database,
        account,
        token_hash="6" * 64,
        absolute_expires_at=future_expiry,
        revoked_at=cutoff,
    )
    revoked_recent = _insert_raw_session(
        pg_database,
        account,
        token_hash="7" * 64,
        absolute_expires_at=future_expiry,
        revoked_at=cutoff + timedelta(hours=1),
    )
    assert _count_sessions(pg_database) == 7

    assert session_service.delete_expired(pg_database, now=now) == 2

    remaining = _session_ids(pg_database)
    assert long_expired.id not in remaining
    assert revoked_long.id not in remaining
    for kept in (
        exact_expired,
        recent_expired,
        active,
        revoked_exact,
        revoked_recent,
    ):
        assert kept.id in remaining
    assert _count_sessions(pg_database) == 5

    # Idempotent: a second pass finds nothing to delete.
    assert session_service.delete_expired(pg_database, now=now) == 0


def test_delete_expired_uses_the_injected_clock_when_now_is_omitted(
    pg_database: Database,
) -> None:
    account = _create_account(pg_database)
    now = FIXED
    cutoff = now - ONE_DAY
    expired = _insert_raw_session(
        pg_database,
        account,
        token_hash="8" * 64,
        absolute_expires_at=cutoff - timedelta(seconds=1),
    )
    recent = _insert_raw_session(
        pg_database,
        account,
        token_hash="9" * 64,
        absolute_expires_at=cutoff,
    )

    with access_time.freeze(now):
        assert session_service.delete_expired(pg_database) == 1

    remaining = _session_ids(pg_database)
    assert expired.id not in remaining
    assert recent.id in remaining


# ---------------------------------------------------------------------------
# The lifecycle service accepts a DatabaseTarget directly
# ---------------------------------------------------------------------------


def test_lifecycle_accepts_database_target_directly(
    pg_target: DatabaseTarget,
) -> None:
    account = repository.insert_account(
        "psicologa", "psychologist", "hash", pg_target
    )

    with access_time.freeze(FIXED):
        created = session_service.create(
            account, pg_target, absolute_seconds=ABSOLUTE_SECONDS
        )

    with access_time.freeze(FIXED + timedelta(minutes=1)):
        rotated = session_service.rotate(created.token, pg_target)
    assert rotated is not None

    assert (
        session_service.revoke(
            rotated.session.id,
            pg_target,
            now=FIXED + timedelta(minutes=2),
        )
        is True
    )
    assert (
        session_service.revoke_all_for_account(
            account.id, pg_target, now=FIXED + timedelta(minutes=3)
        )
        == 0
    )
    assert session_service.delete_expired(pg_target, now=FIXED) == 0
