"""Provisioning and manual reset tests for Spec 020 (T8).

Everything runs against a real PostgreSQL schema provided by ``pg_target``
(``TEST_DATABASE_URL`` is mandatory; no ``skip``/``xfail`` and no database
mocks). Only the audit function is monkeypatched to prove fail-closed
atomicity.

Covers RF-2, RF-20, RF-21, RNF-7 and D13, plus TC-020-004/CL-6 for the exact
role catalogue.
"""

import logging

import pytest

from consultorio.persistence import access_repository as accounts
from consultorio.persistence.access_repository import Account
from consultorio.persistence.database import Database, DatabaseTarget
from consultorio.services import access_service
from consultorio.services.access_service import (
    ACCOUNT_EXISTS,
    ACCOUNT_NOT_FOUND,
    INVALID_PASSWORD,
    INVALID_ROLE,
    ROLE_ADMINISTRATOR,
    ROLE_PSYCHOLOGIST,
)
from consultorio.services.password_service import verify_password

INITIAL_PASSWORD = "TemporalInicial-2026"
NEW_PASSWORD = "TemporalNueva-2026"
OTHER_PASSWORD = "TemporalOtra-2026"


@pytest.fixture()
def pg_database(pg_target: DatabaseTarget) -> Database:
    database = Database(pg_target)
    database.ensure_schema()
    return database


# ---------------------------------------------------------------------------
# Small query helpers (read-only evidence for assertions)
# ---------------------------------------------------------------------------


def _count_users(database: Database) -> int:
    with database.connection() as connection:
        row = connection.execute(
            "SELECT count(*) AS total FROM users"
        ).fetchone()
    return int(row["total"])


def _audit_rows(database: Database, action: str | None = None) -> list[dict]:
    query = (
        "SELECT id, occurred_at, actor_account_id, actor_username, action, "
        "result, resource_type, resource_id, reason FROM audit_log"
    )
    params: tuple[object, ...] = ()
    if action is not None:
        query += " WHERE action = %s"
        params = (action,)
    query += " ORDER BY id"
    with database.connection() as connection:
        return list(connection.execute(query, params).fetchall())


def _insert_session(database: Database, account_id: int, marker: str) -> int:
    with database.transaction() as connection:
        row = connection.execute(
            """
            INSERT INTO sessions (
                token_hash, account_id, csrf_token, absolute_expires_at
            ) VALUES (%s, %s, %s, now() + interval '8 hours')
            RETURNING id
            """,
            (f"hash-{marker}", account_id, f"csrf-{marker}"),
        ).fetchone()
    return int(row["id"])


def _session_revoked_at(database: Database, account_id: int) -> dict[int, object]:
    with database.connection() as connection:
        rows = connection.execute(
            """
            SELECT id, revoked_at FROM sessions
             WHERE account_id = %s
             ORDER BY id
            """,
            (account_id,),
        ).fetchall()
    return {int(row["id"]): row["revoked_at"] for row in rows}


# ---------------------------------------------------------------------------
# 1. Both approved roles, mandatory change, verifiable hash and audit trail
# ---------------------------------------------------------------------------


def test_provision_account_creates_both_roles_with_mandatory_change(
    pg_database: Database,
) -> None:
    administrator = access_service.provision_account(
        "admin", ROLE_ADMINISTRATOR, INITIAL_PASSWORD, pg_database
    )
    psychologist = access_service.provision_account(
        "psicologa", ROLE_PSYCHOLOGIST, OTHER_PASSWORD, pg_database
    )

    assert isinstance(administrator, Account)
    assert isinstance(psychologist, Account)
    assert administrator.id != psychologist.id
    assert _count_users(pg_database) == 2

    expected = (
        (administrator, ROLE_ADMINISTRATOR, INITIAL_PASSWORD),
        (psychologist, ROLE_PSYCHOLOGIST, OTHER_PASSWORD),
    )
    for account, role, password in expected:
        stored = accounts.get_by_id(account.id, pg_database)
        assert stored == account
        assert account.role == role
        assert account.must_change_password is True
        assert account.password_changed_at is None
        assert account.password_hash != password
        assert password not in account.password_hash
        assert verify_password(password, account.password_hash) is True

    rows = _audit_rows(pg_database, "account_provisioned")
    assert len(rows) == 2
    by_actor = {row["actor_username"]: row for row in rows}
    assert set(by_actor) == {"admin", "psicologa"}

    for account, role, _password in expected:
        row = by_actor[account.username]
        assert row["actor_account_id"] == account.id
        assert row["result"] == "success"
        assert row["reason"] == "provisioning"
        assert row["resource_type"] is None
        assert row["resource_id"] is None
        assert row["occurred_at"].tzinfo is not None


# ---------------------------------------------------------------------------
# 2. Username normalization and canonical audit actor
# ---------------------------------------------------------------------------


def test_provision_account_normalizes_username_and_audits_canonical_actor(
    pg_database: Database,
) -> None:
    account = access_service.provision_account(
        "  Admin ", ROLE_ADMINISTRATOR, INITIAL_PASSWORD, pg_database
    )

    assert isinstance(account, Account)
    assert account.username == "admin"
    assert accounts.get_by_username("  ADMIN  ", pg_database) == account

    rows = _audit_rows(pg_database, "account_provisioned")
    assert len(rows) == 1
    assert rows[0]["actor_username"] == "admin"
    assert rows[0]["actor_account_id"] == account.id


# ---------------------------------------------------------------------------
# 3. Duplicates are rejected without overwriting or a second audit row
# ---------------------------------------------------------------------------


def test_provision_account_duplicate_is_rejected_without_overwrite(
    pg_database: Database,
) -> None:
    first = access_service.provision_account(
        "Admin", ROLE_ADMINISTRATOR, INITIAL_PASSWORD, pg_database
    )
    assert isinstance(first, Account)

    duplicate = access_service.provision_account(
        "  ADMIN  ", ROLE_PSYCHOLOGIST, NEW_PASSWORD, pg_database
    )

    assert duplicate == ACCOUNT_EXISTS
    assert _count_users(pg_database) == 1

    stored = accounts.get_by_username("admin", pg_database)
    assert stored is not None
    assert stored.id == first.id
    assert stored.role == ROLE_ADMINISTRATOR
    assert verify_password(INITIAL_PASSWORD, stored.password_hash) is True
    assert verify_password(NEW_PASSWORD, stored.password_hash) is False

    rows = _audit_rows(pg_database, "account_provisioned")
    assert len(rows) == 1


# ---------------------------------------------------------------------------
# 4. TC-020-004 / CL-6 — exact role catalogue, no row and no audit
# ---------------------------------------------------------------------------


def test_provision_account_invalid_role_is_rejected(
    pg_database: Database,
) -> None:
    """TC-020-004 / CL-6: a role outside the catalogue never reaches storage."""
    result = access_service.provision_account(
        "admin", "superadmin", INITIAL_PASSWORD, pg_database
    )

    assert result == INVALID_ROLE
    assert _count_users(pg_database) == 0
    assert _audit_rows(pg_database) == []


# ---------------------------------------------------------------------------
# 5. Password policy failures leave no account and no audit row
# ---------------------------------------------------------------------------


def test_provision_account_rejects_short_and_username_passwords(
    pg_database: Database,
) -> None:
    short = access_service.provision_account(
        "corto", ROLE_ADMINISTRATOR, "corta", pg_database
    )
    same_as_username = access_service.provision_account(
        "administradora", ROLE_ADMINISTRATOR, "administradora", pg_database
    )

    assert short == INVALID_PASSWORD
    assert same_as_username == INVALID_PASSWORD
    assert _count_users(pg_database) == 0
    assert _audit_rows(pg_database) == []


# ---------------------------------------------------------------------------
# 6. Reset of an unknown account is controlled and not audited
# ---------------------------------------------------------------------------


def test_reset_password_unknown_account_returns_not_found(
    pg_database: Database,
) -> None:
    result = access_service.reset_password(
        "  NOBODY  ", NEW_PASSWORD, pg_database
    )

    assert result == ACCOUNT_NOT_FOUND
    assert _audit_rows(pg_database) == []


# ---------------------------------------------------------------------------
# 7. Successful reset: new hash, mandatory change, audit
# ---------------------------------------------------------------------------


def test_reset_password_updates_hash_and_audits_success(
    pg_database: Database,
) -> None:
    account = access_service.provision_account(
        "admin", ROLE_ADMINISTRATOR, INITIAL_PASSWORD, pg_database
    )
    assert isinstance(account, Account)
    previous = accounts.get_by_id(account.id, pg_database)
    assert previous is not None

    updated = access_service.reset_password(
        "  ADMIN  ", NEW_PASSWORD, pg_database
    )

    assert isinstance(updated, Account)
    assert updated.id == account.id
    assert updated.password_hash != previous.password_hash
    assert updated.must_change_password is True
    assert updated.password_changed_at is None
    assert verify_password(NEW_PASSWORD, updated.password_hash) is True
    assert verify_password(INITIAL_PASSWORD, updated.password_hash) is False
    assert accounts.get_by_id(account.id, pg_database) == updated

    rows = _audit_rows(pg_database, "password_reset")
    assert len(rows) == 1
    assert rows[0]["actor_account_id"] == account.id
    assert rows[0]["actor_username"] == "admin"
    assert rows[0]["result"] == "success"
    assert rows[0]["reason"] == "manual_reset"
    assert rows[0]["resource_type"] is None
    assert rows[0]["resource_id"] is None


# ---------------------------------------------------------------------------
# 8. Reset revokes every active session of the account and no other account's
# ---------------------------------------------------------------------------


def test_reset_password_revokes_all_sessions_of_the_account_only(
    pg_database: Database,
) -> None:
    account = access_service.provision_account(
        "admin", ROLE_ADMINISTRATOR, INITIAL_PASSWORD, pg_database
    )
    other = access_service.provision_account(
        "psicologa", ROLE_PSYCHOLOGIST, OTHER_PASSWORD, pg_database
    )
    assert isinstance(account, Account)
    assert isinstance(other, Account)

    first = _insert_session(pg_database, account.id, "admin-1")
    second = _insert_session(pg_database, account.id, "admin-2")
    untouched = _insert_session(pg_database, other.id, "psicologa-1")

    updated = access_service.reset_password(
        "admin", NEW_PASSWORD, pg_database
    )

    assert isinstance(updated, Account)
    revoked = _session_revoked_at(pg_database, account.id)
    assert revoked[first] is not None
    assert revoked[second] is not None

    other_sessions = _session_revoked_at(pg_database, other.id)
    assert other_sessions[untouched] is None


# ---------------------------------------------------------------------------
# 9. The previous password cannot be reused; nothing changes
# ---------------------------------------------------------------------------


def test_reset_password_rejects_previous_password_without_side_effects(
    pg_database: Database,
) -> None:
    account = access_service.provision_account(
        "admin", ROLE_ADMINISTRATOR, INITIAL_PASSWORD, pg_database
    )
    assert isinstance(account, Account)
    before = accounts.get_by_id(account.id, pg_database)
    assert before is not None
    session_id = _insert_session(pg_database, account.id, "admin-1")
    audit_before = _audit_rows(pg_database)

    result = access_service.reset_password(
        "admin", INITIAL_PASSWORD, pg_database
    )

    assert result == INVALID_PASSWORD
    after = accounts.get_by_id(account.id, pg_database)
    assert after == before
    assert after is not None
    assert after.password_hash == before.password_hash
    assert after.updated_at == before.updated_at
    assert _session_revoked_at(pg_database, account.id)[session_id] is None
    assert _audit_rows(pg_database) == audit_before


# ---------------------------------------------------------------------------
# 10. A reset that violates the policy changes nothing and is not audited
# ---------------------------------------------------------------------------


def test_reset_password_rejects_policy_violation_without_side_effects(
    pg_database: Database,
) -> None:
    account = access_service.provision_account(
        "admin", ROLE_ADMINISTRATOR, INITIAL_PASSWORD, pg_database
    )
    assert isinstance(account, Account)
    before = accounts.get_by_id(account.id, pg_database)
    assert before is not None
    session_id = _insert_session(pg_database, account.id, "admin-1")
    audit_before = _audit_rows(pg_database)

    result = access_service.reset_password("admin", "corta", pg_database)

    assert result == INVALID_PASSWORD
    after = accounts.get_by_id(account.id, pg_database)
    assert after == before
    assert _session_revoked_at(pg_database, account.id)[session_id] is None
    assert _audit_rows(pg_database) == audit_before


# ---------------------------------------------------------------------------
# 11. Fail-closed atomicity: a failing audit rolls back every effect
# ---------------------------------------------------------------------------


def test_provision_account_rolls_back_when_audit_fails(
    pg_database: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _fail_audit(*args: object, **kwargs: object) -> int:
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(access_service, "insert_audit", _fail_audit)

    with pytest.raises(RuntimeError):
        access_service.provision_account(
            "admin", ROLE_ADMINISTRATOR, INITIAL_PASSWORD, pg_database
        )

    assert _count_users(pg_database) == 0
    assert _audit_rows(pg_database) == []


def test_reset_password_rolls_back_when_audit_fails(
    pg_database: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    account = access_service.provision_account(
        "admin", ROLE_ADMINISTRATOR, INITIAL_PASSWORD, pg_database
    )
    assert isinstance(account, Account)
    before = accounts.get_by_id(account.id, pg_database)
    assert before is not None
    first = _insert_session(pg_database, account.id, "admin-1")
    second = _insert_session(pg_database, account.id, "admin-2")
    audit_before = _audit_rows(pg_database)

    def _fail_audit(*args: object, **kwargs: object) -> int:
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(access_service, "insert_audit", _fail_audit)

    with pytest.raises(RuntimeError):
        access_service.reset_password("admin", NEW_PASSWORD, pg_database)

    after = accounts.get_by_id(account.id, pg_database)
    assert after == before
    assert verify_password(INITIAL_PASSWORD, after.password_hash) is True
    assert verify_password(NEW_PASSWORD, after.password_hash) is False

    revoked = _session_revoked_at(pg_database, account.id)
    assert revoked[first] is None
    assert revoked[second] is None
    assert _audit_rows(pg_database) == audit_before


# ---------------------------------------------------------------------------
# 12. RNF-7 — neither the password nor the hash reaches the logs
# ---------------------------------------------------------------------------


def test_service_never_logs_passwords_or_hashes(
    pg_database: Database,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)

    account = access_service.provision_account(
        "admin", ROLE_ADMINISTRATOR, INITIAL_PASSWORD, pg_database
    )
    assert isinstance(account, Account)
    stored = accounts.get_by_id(account.id, pg_database)
    assert stored is not None
    old_hash = stored.password_hash

    updated = access_service.reset_password(
        "admin", NEW_PASSWORD, pg_database
    )
    assert isinstance(updated, Account)
    new_hash = updated.password_hash

    for secret in (INITIAL_PASSWORD, NEW_PASSWORD, old_hash, new_hash):
        assert secret not in caplog.text


# ---------------------------------------------------------------------------
# 13. The service accepts a DatabaseTarget directly
# ---------------------------------------------------------------------------


def test_service_accepts_database_target_directly(
    pg_target: DatabaseTarget,
) -> None:
    account = access_service.provision_account(
        "admin", ROLE_ADMINISTRATOR, INITIAL_PASSWORD, pg_target
    )
    assert isinstance(account, Account)

    updated = access_service.reset_password("admin", NEW_PASSWORD, pg_target)

    assert isinstance(updated, Account)
    assert accounts.get_by_username("admin", pg_target) == updated
