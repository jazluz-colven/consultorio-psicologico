"""Retention and maintenance service tests for Spec 020 (T21).

Everything runs against a real PostgreSQL schema provided by ``pg_target``
(``TEST_DATABASE_URL`` is mandatory; no ``skip``/``xfail`` and no database
mocks). ``access_time.freeze`` makes the cutoffs deterministic, exactly like the
T12/T14/T10 suites.

Covers TC-020-034 (audit purge only removes rows strictly older than 365 days,
``--dry-run`` reports without deleting, the exact boundary is kept and batching
does not change the result), the 30-day login-attempt retention and the reuse of
the one-day session cleanup, plus the requirement that a purge never deletes by
actor or result (only by age). No route, template or screen is involved.
"""

from datetime import UTC, datetime, timedelta

import pytest

from consultorio.persistence.access_repository import insert_account
from consultorio.persistence.database import Database, DatabaseTarget
from consultorio.services import (
    access_time,
    audit_service,
    login_service,
    session_service,
)
from consultorio.services.audit_service import AuditEntry

FIXED = datetime(2026, 11, 18, 10, 0, 0, tzinfo=UTC)
AUDIT_RETENTION_DAYS = 365
LOGIN_RETENTION_DAYS = 30
SESSION_RETENTION_DAYS = 1


@pytest.fixture()
def pg_database(pg_target: DatabaseTarget) -> Database:
    database = Database(pg_target)
    database.ensure_schema()
    return database


def _make_account(
    database: Database,
    username: str = "admin",
    role: str = "administrator",
) -> int:
    account = insert_account(
        username,
        role,
        "hash-not-a-real-password",
        database,
        must_change_password=True,
    )
    return account.id


def _count(database: Database, table: str) -> int:
    with database.connection() as connection:
        row = connection.execute(
            f"SELECT count(*) AS total FROM {table}"
        ).fetchone()
    return int(row["total"])


def _audit_ids(database: Database) -> set[int]:
    with database.connection() as connection:
        rows = connection.execute("SELECT id FROM audit_log").fetchall()
    return {int(row["id"]) for row in rows}


def _write_audit(
    database: Database,
    occurred_at: datetime,
    *,
    actor: str = "admin",
    result: str = "success",
) -> int:
    return audit_service.write(
        AuditEntry(
            action="login",
            result=result,
            actor_username=actor,
            actor_account_id=None,
            occurred_at=occurred_at,
        ),
        database,
    )


def _seed_login_attempt(
    database: Database,
    attempted_at: datetime,
    *,
    username: str = "admin",
    success: bool = False,
) -> None:
    with database.transaction() as connection:
        connection.execute(
            """
            INSERT INTO login_attempts (username, account_id, attempted_at, success)
            VALUES (%s, NULL, %s, %s)
            """,
            (username, attempted_at, success),
        )


def _seed_session(
    database: Database,
    account_id: int,
    *,
    token_hash: str,
    absolute_expires_at: datetime,
    revoked_at: datetime | None = None,
    created_at: datetime = FIXED,
) -> None:
    with database.transaction() as connection:
        connection.execute(
            """
            INSERT INTO sessions (
                token_hash, account_id, csrf_token, created_at, last_seen_at,
                absolute_expires_at, revoked_at
            ) VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (
                token_hash,
                account_id,
                f"csrf-{token_hash}",
                created_at,
                created_at,
                absolute_expires_at,
                revoked_at,
            ),
        )


# ---------------------------------------------------------------------------
# TC-020-034 — audit purge: strict 365-day cutoff, dry-run and batching
# ---------------------------------------------------------------------------


def test_tc_020_034_purge_deletes_only_audit_rows_older_than_retention(
    pg_database: Database,
) -> None:
    account_id = _make_account(pg_database)
    _seed_login_attempt(pg_database, FIXED - timedelta(days=400))
    _seed_session(
        pg_database,
        account_id,
        token_hash="old-session",
        absolute_expires_at=FIXED - timedelta(days=2),
    )

    cutoff = FIXED - timedelta(days=AUDIT_RETENTION_DAYS)
    older = _write_audit(pg_database, cutoff - timedelta(seconds=1))
    boundary = _write_audit(pg_database, cutoff)
    recent = _write_audit(pg_database, FIXED)

    users_before = _count(pg_database, "users")
    sessions_before = _count(pg_database, "sessions")
    attempts_before = _count(pg_database, "login_attempts")

    deleted = audit_service.purge_older_than(
        pg_database,
        retention_days=AUDIT_RETENTION_DAYS,
        now=FIXED,
    )

    assert deleted == 1
    assert _audit_ids(pg_database) == {boundary, recent}
    assert older not in _audit_ids(pg_database)
    assert _count(pg_database, "users") == users_before
    assert _count(pg_database, "sessions") == sessions_before
    assert _count(pg_database, "login_attempts") == attempts_before


def test_tc_020_034_dry_run_counts_rows_without_deleting(
    pg_database: Database,
) -> None:
    cutoff = FIXED - timedelta(days=AUDIT_RETENTION_DAYS)
    old_ids = {
        _write_audit(pg_database, cutoff - timedelta(days=index + 1))
        for index in range(3)
    }
    boundary = _write_audit(pg_database, cutoff)
    recent = _write_audit(pg_database, FIXED)
    before = _audit_ids(pg_database)

    reported = audit_service.purge_older_than(
        pg_database,
        retention_days=AUDIT_RETENTION_DAYS,
        now=FIXED,
        dry_run=True,
    )

    assert reported == len(old_ids)
    assert _audit_ids(pg_database) == before
    assert before == old_ids | {boundary, recent}


@pytest.mark.parametrize("batch_size", [1, 2, 3, 10])
def test_tc_020_034_batching_returns_the_same_deleted_count(
    pg_database: Database, batch_size: int
) -> None:
    cutoff = FIXED - timedelta(days=AUDIT_RETENTION_DAYS)
    old_ids = {
        _write_audit(pg_database, cutoff - timedelta(days=index + 1))
        for index in range(7)
    }
    boundary = _write_audit(pg_database, cutoff)
    recent = _write_audit(pg_database, FIXED)

    deleted = audit_service.purge_older_than(
        pg_database,
        retention_days=AUDIT_RETENTION_DAYS,
        now=FIXED,
        batch_size=batch_size,
    )

    assert deleted == len(old_ids)
    assert _audit_ids(pg_database) == {boundary, recent}


def test_tc_020_034_batch_size_does_not_change_the_dry_run_count(
    pg_database: Database,
) -> None:
    cutoff = FIXED - timedelta(days=AUDIT_RETENTION_DAYS)
    for index in range(5):
        _write_audit(pg_database, cutoff - timedelta(days=index + 1))
    before = _audit_ids(pg_database)

    reported = audit_service.purge_older_than(
        pg_database,
        retention_days=AUDIT_RETENTION_DAYS,
        now=FIXED,
        batch_size=2,
        dry_run=True,
    )

    assert reported == 5
    assert _audit_ids(pg_database) == before


def test_tc_020_034_purge_deletes_old_rows_regardless_of_actor_or_result(
    pg_database: Database,
) -> None:
    cutoff = FIXED - timedelta(days=AUDIT_RETENTION_DAYS)
    old_ids = set()
    for actor in ("admin", "psicologa"):
        for result in ("success", "failure", "denied"):
            old_ids.add(
                _write_audit(
                    pg_database,
                    cutoff - timedelta(seconds=1),
                    actor=actor,
                    result=result,
                )
            )
    boundary = _write_audit(pg_database, cutoff)
    recent = _write_audit(pg_database, FIXED)

    deleted = audit_service.purge_older_than(
        pg_database,
        retention_days=AUDIT_RETENTION_DAYS,
        now=FIXED,
    )

    assert deleted == len(old_ids)
    assert _audit_ids(pg_database) == {boundary, recent}


@pytest.mark.parametrize("batch_size", [0, -1, 1.5, "10", True])
def test_tc_020_034_purge_rejects_invalid_batch_size(
    pg_database: Database, batch_size: object
) -> None:
    cutoff = FIXED - timedelta(days=AUDIT_RETENTION_DAYS)
    audit_id = _write_audit(pg_database, cutoff - timedelta(seconds=1))

    with pytest.raises(ValueError):
        audit_service.purge_older_than(
            pg_database,
            retention_days=AUDIT_RETENTION_DAYS,
            now=FIXED,
            batch_size=batch_size,  # type: ignore[arg-type]
        )

    assert _audit_ids(pg_database) == {audit_id}


# ---------------------------------------------------------------------------
# login_attempts — 30-day retention, strict cutoff, only its own table
# ---------------------------------------------------------------------------


def test_login_attempts_purge_deletes_only_rows_older_than_30_days(
    pg_database: Database,
) -> None:
    account_id = _make_account(pg_database)
    _write_audit(pg_database, FIXED - timedelta(days=400))
    _seed_session(
        pg_database,
        account_id,
        token_hash="old-session",
        absolute_expires_at=FIXED - timedelta(days=2),
    )

    cutoff = FIXED - timedelta(days=LOGIN_RETENTION_DAYS)
    _seed_login_attempt(pg_database, cutoff - timedelta(seconds=1))
    _seed_login_attempt(pg_database, cutoff)
    _seed_login_attempt(pg_database, FIXED)

    audit_before = _count(pg_database, "audit_log")
    sessions_before = _count(pg_database, "sessions")

    deleted = login_service.purge_older_than(
        pg_database,
        retention_days=LOGIN_RETENTION_DAYS,
        now=FIXED,
    )

    assert deleted == 1
    assert _count(pg_database, "login_attempts") == 2
    assert _count(pg_database, "audit_log") == audit_before
    assert _count(pg_database, "sessions") == sessions_before


def test_login_attempts_purge_dry_run_counts_without_deleting(
    pg_database: Database,
) -> None:
    cutoff = FIXED - timedelta(days=LOGIN_RETENTION_DAYS)
    for index in range(3):
        _seed_login_attempt(
            pg_database, cutoff - timedelta(seconds=index + 1)
        )
    _seed_login_attempt(pg_database, cutoff)
    _seed_login_attempt(pg_database, FIXED)
    before = _count(pg_database, "login_attempts")

    reported = login_service.purge_older_than(
        pg_database,
        retention_days=LOGIN_RETENTION_DAYS,
        now=FIXED,
        dry_run=True,
    )

    assert reported == 3
    assert _count(pg_database, "login_attempts") == before


def test_login_attempts_purge_uses_30_days_by_default(
    pg_database: Database,
) -> None:
    _seed_login_attempt(
        pg_database, FIXED - timedelta(days=LOGIN_RETENTION_DAYS, seconds=1)
    )
    _seed_login_attempt(pg_database, FIXED - timedelta(days=LOGIN_RETENTION_DAYS))

    deleted = login_service.purge_older_than(pg_database, now=FIXED)

    assert deleted == 1
    assert _count(pg_database, "login_attempts") == 1


@pytest.mark.parametrize("retention_days", [0, -1, 1.5, "30", True])
def test_login_attempts_purge_rejects_invalid_retention(
    pg_database: Database, retention_days: object
) -> None:
    _seed_login_attempt(pg_database, FIXED - timedelta(days=400))

    with pytest.raises(ValueError):
        login_service.purge_older_than(
            pg_database,
            retention_days=retention_days,  # type: ignore[arg-type]
            now=FIXED,
        )

    assert _count(pg_database, "login_attempts") == 1


def test_login_attempts_purge_rejects_naive_now(pg_database: Database) -> None:
    _seed_login_attempt(pg_database, FIXED - timedelta(days=400))

    with pytest.raises(ValueError):
        login_service.purge_older_than(
            pg_database, now=datetime(2026, 11, 18, 10, 0)
        )

    assert _count(pg_database, "login_attempts") == 1


# ---------------------------------------------------------------------------
# sessions — the one-day rule is reused, never duplicated
# ---------------------------------------------------------------------------


def _seed_session_scenarios(database: Database, account_id: int) -> None:
    _seed_session(
        database,
        account_id,
        token_hash="active",
        absolute_expires_at=FIXED + timedelta(hours=8),
    )
    _seed_session(
        database,
        account_id,
        token_hash="expired-old",
        absolute_expires_at=FIXED - timedelta(days=SESSION_RETENTION_DAYS, seconds=1),
    )
    _seed_session(
        database,
        account_id,
        token_hash="expired-boundary",
        absolute_expires_at=FIXED - timedelta(days=SESSION_RETENTION_DAYS),
    )
    _seed_session(
        database,
        account_id,
        token_hash="revoked-old",
        absolute_expires_at=FIXED + timedelta(hours=8),
        revoked_at=FIXED - timedelta(days=SESSION_RETENTION_DAYS, seconds=1),
    )
    _seed_session(
        database,
        account_id,
        token_hash="revoked-boundary",
        absolute_expires_at=FIXED + timedelta(hours=8),
        revoked_at=FIXED - timedelta(days=SESSION_RETENTION_DAYS),
    )


def test_session_cleanup_dry_run_uses_one_day_rule_without_deleting(
    pg_database: Database,
) -> None:
    account_id = _make_account(pg_database)
    _seed_session_scenarios(pg_database, account_id)
    before = _count(pg_database, "sessions")

    reported = session_service.delete_expired(
        pg_database, now=FIXED, dry_run=True
    )

    assert reported == 2
    assert _count(pg_database, "sessions") == before


def test_session_cleanup_deletes_after_a_dry_run(
    pg_database: Database,
) -> None:
    account_id = _make_account(pg_database)
    _seed_session_scenarios(pg_database, account_id)

    assert session_service.delete_expired(pg_database, now=FIXED, dry_run=True) == 2
    deleted = session_service.delete_expired(pg_database, now=FIXED)

    assert deleted == 2
    with pg_database.connection() as connection:
        remaining = connection.execute(
            "SELECT token_hash FROM sessions ORDER BY token_hash"
        ).fetchall()
    assert [row["token_hash"] for row in remaining] == [
        "active",
        "expired-boundary",
        "revoked-boundary",
    ]


def test_session_cleanup_uses_the_injected_clock_for_the_one_day_rule(
    pg_database: Database,
) -> None:
    account_id = _make_account(pg_database)
    _seed_session(
        pg_database,
        account_id,
        token_hash="expired-old",
        absolute_expires_at=FIXED - timedelta(days=2),
    )

    with access_time.freeze(FIXED):
        assert session_service.delete_expired(pg_database) == 1
    assert _count(pg_database, "sessions") == 0
