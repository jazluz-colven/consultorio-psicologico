"""Account repository tests for Spec 020 (T7).

Covers the accounts slice only (no sessions, login attempts or audit):

* RF-2 / RF-21 — a stored account keeps exactly one approved role and the
  public data (id, timestamps, role, hash) is returned.
* RF-20 / CL-6 — ``must_change_password`` defaults to ``True`` with a ``NULL``
  ``password_changed_at`` and the manual reset / successful change transitions
  are driven only by the caller.
* TC-020-005 — case/space-only duplicate usernames are rejected by PostgreSQL
  (``users_username_lower_key``); the repository does not translate the error.

Everything runs against a real PostgreSQL schema provided by ``pg_target``
(``TEST_DATABASE_URL`` is mandatory; no ``skip``/``xfail`` and no DB mocks).
"""

import time
from datetime import datetime, timezone

import psycopg.errors as pg_errors
import pytest

from consultorio.persistence import access_repository as accounts
from consultorio.persistence.access_repository import Account
from consultorio.persistence.database import Database, DatabaseTarget


@pytest.fixture()
def pg_database(pg_target: DatabaseTarget) -> Database:
    database = Database(pg_target)
    database.ensure_schema()
    return database


def _count_users(database: Database) -> int:
    with database.connection() as connection:
        row = connection.execute(
            "SELECT count(*) AS total FROM users"
        ).fetchone()
    return int(row["total"])


def _stored_username(database: Database, account_id: int) -> str:
    with database.connection() as connection:
        row = connection.execute(
            "SELECT username FROM users WHERE id = %s",
            (account_id,),
        ).fetchone()
    return row["username"]


# ---------------------------------------------------------------------------
# insert_account — roles, defaults and timestamps
# ---------------------------------------------------------------------------


def test_insert_account_persists_administrator_and_psychologist(
    pg_database: Database,
) -> None:
    administrator = accounts.insert_account(
        "Admin", "administrator", "hash-administrator", pg_database
    )
    psychologist = accounts.insert_account(
        "Psicologa", "psychologist", "hash-psychologist", pg_database
    )

    assert isinstance(administrator, Account)
    assert isinstance(psychologist, Account)
    assert administrator.id >= 1
    assert psychologist.id >= 1
    assert administrator.id != psychologist.id

    assert administrator.username == "admin"
    assert administrator.role == "administrator"
    assert administrator.password_hash == "hash-administrator"
    assert psychologist.username == "psicologa"
    assert psychologist.role == "psychologist"
    assert psychologist.password_hash == "hash-psychologist"

    for account in (administrator, psychologist):
        assert account.must_change_password is True
        assert account.password_changed_at is None
        assert account.created_at is not None
        assert account.updated_at is not None

    # The returned values match what was really stored.
    assert accounts.get_by_id(administrator.id, pg_database) == administrator
    assert accounts.get_by_id(psychologist.id, pg_database) == psychologist
    assert _count_users(pg_database) == 2


def test_insert_account_normalizes_spaces_and_case(
    pg_database: Database,
) -> None:
    created = accounts.insert_account(
        "  PsicoLoga  ", "psychologist", "hash", pg_database
    )

    assert created.username == "psicologa"
    assert _stored_username(pg_database, created.id) == "psicologa"


# ---------------------------------------------------------------------------
# get_by_username / get_by_id — normalized lookups and missing rows
# ---------------------------------------------------------------------------


def test_get_by_username_normalizes_case_and_spaces(
    pg_database: Database,
) -> None:
    created = accounts.insert_account(
        "  Admin ", "administrator", "hash", pg_database
    )
    assert created.username == "admin"

    found = accounts.get_by_username("  ADMIN ", pg_database)

    assert found is not None
    assert found.id == created.id
    assert found.username == "admin"
    assert found.role == "administrator"


def test_get_by_username_unknown_returns_none(
    pg_database: Database,
) -> None:
    assert accounts.get_by_username("nadie", pg_database) is None
    assert accounts.get_by_username("  NADIE  ", pg_database) is None


def test_get_by_id_found_and_unknown_returns_none(
    pg_database: Database,
) -> None:
    created = accounts.insert_account(
        "Psicologa", "psychologist", "hash", pg_database
    )

    assert accounts.get_by_id(created.id, pg_database) == created
    assert accounts.get_by_id(999999, pg_database) is None


def test_get_by_username_normalized_lookup_does_not_duplicate(
    pg_database: Database,
) -> None:
    created = accounts.insert_account(
        "  Admin ", "administrator", "hash", pg_database
    )

    for candidate in ("admin", " ADMIN ", "Admin", "\tadmin\n"):
        found = accounts.get_by_username(candidate, pg_database)
        assert found is not None
        assert found.id == created.id

    assert _count_users(pg_database) == 1


# ---------------------------------------------------------------------------
# TC-020-005 — uniqueness is enforced by PostgreSQL, not translated
# ---------------------------------------------------------------------------


def test_duplicate_username_ignoring_case_raises_unique_violation(
    pg_database: Database,
) -> None:
    accounts.insert_account(
        "Admin", "administrator", "hash-admin", pg_database
    )

    with pytest.raises(pg_errors.UniqueViolation) as excinfo:
        accounts.insert_account(
            "  ADMIN  ", "administrator", "hash-duplicate", pg_database
        )

    assert excinfo.value.diag.constraint_name == "users_username_lower_key"
    assert _count_users(pg_database) == 1


# ---------------------------------------------------------------------------
# update_password — manual reset (T8) and unknown id
# ---------------------------------------------------------------------------


def test_update_password_manual_reset_keeps_must_change(
    pg_database: Database,
) -> None:
    created = accounts.insert_account(
        "Admin", "administrator", "hash-initial", pg_database
    )
    # Separate transactions: make the ``updated_at = now()`` advance visible.
    time.sleep(0.02)

    updated = accounts.update_password(
        created.id,
        "hash-temporary",
        pg_database,
        must_change_password=True,
        password_changed_at=None,
    )

    assert updated is not None
    assert updated.id == created.id
    assert updated.password_hash == "hash-temporary"
    assert updated.must_change_password is True
    assert updated.password_changed_at is None
    assert updated.updated_at > created.updated_at

    assert accounts.get_by_id(created.id, pg_database) == updated


def test_update_password_unknown_id_returns_none(
    pg_database: Database,
) -> None:
    assert (
        accounts.update_password(
            999999,
            "hash-temporary",
            pg_database,
            must_change_password=True,
            password_changed_at=None,
        )
        is None
    )
    assert _count_users(pg_database) == 0


# ---------------------------------------------------------------------------
# mark_password_changed — successful change (T16) and unknown id
# ---------------------------------------------------------------------------


def test_mark_password_changed_clears_flag_and_records_instant(
    pg_database: Database,
) -> None:
    created = accounts.insert_account(
        "Psicologa", "psychologist", "hash-temporary", pg_database
    )
    time.sleep(0.02)
    changed_at = datetime(2026, 11, 20, 10, 0, 0, tzinfo=timezone.utc)

    updated = accounts.mark_password_changed(
        created.id, "hash-final", changed_at, pg_database
    )

    assert updated is not None
    assert updated.id == created.id
    assert updated.password_hash == "hash-final"
    assert updated.must_change_password is False
    assert updated.password_changed_at == changed_at
    assert updated.updated_at > created.updated_at

    assert accounts.get_by_id(created.id, pg_database) == updated


def test_mark_password_changed_unknown_id_returns_none(
    pg_database: Database,
) -> None:
    changed_at = datetime(2026, 11, 20, 10, 0, 0, tzinfo=timezone.utc)

    assert (
        accounts.mark_password_changed(
            999999, "hash-final", changed_at, pg_database
        )
        is None
    )
    assert _count_users(pg_database) == 0


# ---------------------------------------------------------------------------
# Account representation never exposes the stored hash
# ---------------------------------------------------------------------------


def test_account_repr_and_str_do_not_expose_password_hash(
    pg_database: Database,
) -> None:
    created = accounts.insert_account(
        "Admin", "administrator", "super-secret-hash", pg_database
    )

    assert "super-secret-hash" not in repr(created)
    assert "super-secret-hash" not in str(created)
    assert "password_hash" not in repr(created)
    assert "password_hash" not in str(created)


# ---------------------------------------------------------------------------
# The last parameter accepts a DatabaseTarget (the repository owns the scope)
# ---------------------------------------------------------------------------


def test_repository_accepts_database_target_directly(
    pg_target: DatabaseTarget,
) -> None:
    created = accounts.insert_account(
        "Admin", "administrator", "hash", pg_target
    )

    assert created.id >= 1
    found = accounts.get_by_username("  admin  ", pg_target)
    assert found is not None
    assert found.id == created.id
