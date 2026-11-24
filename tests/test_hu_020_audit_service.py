"""Audit service tests for Spec 020 (T12).

Everything runs against a real PostgreSQL schema provided by ``pg_target``
(``TEST_DATABASE_URL`` is mandatory; no ``skip``/``xfail`` and no database
mocks). ``monkeypatch`` is used only to force an audit failure, exactly like the
T8 tests, never to replace the database.

Covers RF-14, RF-15, RF-16, RF-22, RNF-7, RNF-8, RNF-9 and CL-11, plus the
contract for TC-020-029/030/034/043.
"""

import logging
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta, timezone

import pytest

from consultorio.persistence.access_repository import insert_account
from consultorio.persistence.database import Database, DatabaseTarget
from consultorio.services import audit_service
from consultorio.services.audit_service import (
    AuditEntry,
    AuditRecord,
    purge_older_than,
    query,
    write,
    write_best_effort,
    write_in_transaction,
)

FIXED = datetime(2026, 11, 18, 10, 0, 0, tzinfo=UTC)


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


def _row(database: Database, audit_id: int) -> dict:
    with database.connection() as connection:
        return connection.execute(
            """
            SELECT id, occurred_at, actor_account_id, actor_username, action,
                   result, resource_type, resource_id, reason
              FROM audit_log
             WHERE id = %s
            """,
            (audit_id,),
        ).fetchone()


def _valid_entry(**overrides: object) -> AuditEntry:
    values: dict[str, object] = {
        "action": "login",
        "result": "success",
        "actor_username": "admin",
        "actor_account_id": None,
    }
    values.update(overrides)
    return AuditEntry(**values)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# 1. write persists every field, returns the id and normalizes occurred_at
# ---------------------------------------------------------------------------


def test_write_persists_all_fields_and_returns_id(pg_database: Database) -> None:
    account_id = _make_account(pg_database)
    entry = AuditEntry(
        action="appointment_cancel",
        result="failure",
        actor_username="admin",
        actor_account_id=account_id,
        resource_type="appointment",
        resource_id="42",
        reason="not_found",
        occurred_at=FIXED,
    )

    audit_id = write(entry, pg_database)

    assert isinstance(audit_id, int)
    assert audit_id > 0
    stored = _row(pg_database, audit_id)
    assert stored == {
        "id": audit_id,
        "occurred_at": FIXED,
        "actor_account_id": account_id,
        "actor_username": "admin",
        "action": "appointment_cancel",
        "result": "failure",
        "resource_type": "appointment",
        "resource_id": "42",
        "reason": "not_found",
    }
    assert stored["occurred_at"].utcoffset() == timedelta(0)


def test_write_defaults_occurred_at_to_now(pg_database: Database) -> None:
    before = datetime.now(UTC)
    audit_id = write(_valid_entry(), pg_database)
    after = datetime.now(UTC)

    stored = _row(pg_database, audit_id)
    assert before <= stored["occurred_at"] <= after


def test_audit_entry_is_frozen() -> None:
    entry = _valid_entry()
    with pytest.raises(FrozenInstanceError):
        entry.action = "logout"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# 2. Contract validation: bad values raise ValueError and store nothing
# ---------------------------------------------------------------------------

INVALID_OVERRIDES = [
    {"action": "export_all"},
    {"action": ""},
    {"action": None},
    {"result": "ok"},
    {"result": ""},
    {"result": None},
    {"reason": "free_text"},
    {"reason": ""},
    {"actor_username": ""},
    {"actor_username": "   "},
    {"actor_username": None},
    {"actor_username": 123},
    {"actor_account_id": 0},
    {"actor_account_id": -1},
    {"actor_account_id": True},
    {"actor_account_id": "1"},
    {"resource_type": "patient"},
    {"resource_type": "appointment", "resource_id": None},
    {"resource_type": "appointment", "resource_id": "   "},
    {"resource_id": "42"},
    {"occurred_at": datetime(2026, 1, 1)},
]


@pytest.mark.parametrize("overrides", INVALID_OVERRIDES)
def test_invalid_entry_is_rejected_without_writing(
    pg_database: Database, overrides: dict[str, object]
) -> None:
    with pytest.raises(ValueError):
        _valid_entry(**overrides)

    assert _count(pg_database, "audit_log") == 0


# ---------------------------------------------------------------------------
# 3. Known PII fields are rejected by the constructor
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "pii_field", ["patient_name", "phone", "email", "clinical_notes"]
)
def test_unknown_pii_field_is_rejected_by_constructor(pii_field: str) -> None:
    with pytest.raises(TypeError):
        AuditEntry(
            action="login",
            result="success",
            actor_username="admin",
            actor_account_id=None,
            **{pii_field: "dato-sensible"},
        )


# ---------------------------------------------------------------------------
# 4. write_in_transaction shares the caller's transaction
# ---------------------------------------------------------------------------


def test_write_in_transaction_commits_with_the_business_transaction(
    pg_database: Database,
) -> None:
    with pg_database.transaction() as connection:
        audit_id = write_in_transaction(connection, _valid_entry())

    assert _count(pg_database, "audit_log") == 1
    assert _row(pg_database, audit_id)["action"] == "login"


def test_write_in_transaction_rolls_back_with_the_business_transaction(
    pg_database: Database,
) -> None:
    with pytest.raises(RuntimeError):
        with pg_database.transaction() as connection:
            write_in_transaction(connection, _valid_entry())
            raise RuntimeError("business failure")

    assert _count(pg_database, "audit_log") == 0


def test_audit_failure_aborts_a_business_effect_without_partial_state(
    pg_database: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _fail_audit(*args: object, **kwargs: object) -> int:
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(audit_service, "insert_audit", _fail_audit)

    with pytest.raises(RuntimeError):
        with pg_database.transaction() as connection:
            connection.execute(
                """
                INSERT INTO users (username, role, password_hash)
                VALUES (%s, %s, %s)
                """,
                ("admin", "administrator", "hash-not-a-real-password"),
            )
            write_in_transaction(connection, _valid_entry())

    assert _count(pg_database, "users") == 0
    assert _count(pg_database, "audit_log") == 0


# ---------------------------------------------------------------------------
# 5. write propagates failures and leaves no row
# ---------------------------------------------------------------------------


def test_write_propagates_forced_failure_without_a_row(
    pg_database: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _fail_audit(*args: object, **kwargs: object) -> int:
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(audit_service, "insert_audit", _fail_audit)

    with pytest.raises(RuntimeError):
        write(_valid_entry(), pg_database)

    assert _count(pg_database, "audit_log") == 0


def test_write_propagates_database_error_without_a_row(
    pg_database: Database,
) -> None:
    import psycopg.errors as pg_errors

    entry = _valid_entry(actor_account_id=999999)

    with pytest.raises(pg_errors.ForeignKeyViolation):
        write(entry, pg_database)

    assert _count(pg_database, "audit_log") == 0


# ---------------------------------------------------------------------------
# 6. write_best_effort never propagates and logs a WARNING without PII
# ---------------------------------------------------------------------------


def test_write_best_effort_swallows_failure_and_warns(
    pg_database: Database,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def _fail_audit(*args: object, **kwargs: object) -> int:
        raise RuntimeError("patient_name=Ana")

    monkeypatch.setattr(audit_service, "insert_audit", _fail_audit)
    caplog.set_level(logging.WARNING)

    result = write_best_effort(
        _valid_entry(action="agenda_view", reason="audit_unavailable"),
        pg_database,
    )

    assert result is None
    assert _count(pg_database, "audit_log") == 0
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings, "write_best_effort must emit a WARNING"
    assert "agenda_view" in caplog.text
    assert "admin" in caplog.text
    assert "audit_unavailable" in caplog.text
    assert "RuntimeError" in caplog.text
    assert "Ana" not in caplog.text


# ---------------------------------------------------------------------------
# 7. query: filters, descending order and limits
# ---------------------------------------------------------------------------


def _seed_query_rows(database: Database) -> dict[str, int]:
    rows = {
        "t1": AuditEntry(
            action="login",
            result="success",
            actor_username="admin",
            actor_account_id=None,
            occurred_at=datetime(2026, 11, 18, 9, 0, tzinfo=UTC),
        ),
        "t2": AuditEntry(
            action="agenda_view",
            result="success",
            actor_username="psicologa",
            actor_account_id=None,
            occurred_at=datetime(2026, 11, 18, 10, 0, tzinfo=UTC),
        ),
        "t3": AuditEntry(
            action="appointment_detail",
            result="success",
            actor_username="admin",
            actor_account_id=None,
            occurred_at=datetime(2026, 11, 18, 11, 0, tzinfo=UTC),
        ),
        "t4": AuditEntry(
            action="login",
            result="failure",
            actor_username="admin",
            actor_account_id=None,
            reason="invalid_credentials",
            occurred_at=datetime(2026, 11, 18, 12, 0, tzinfo=UTC),
        ),
    }
    return {name: write(entry, database) for name, entry in rows.items()}


def test_query_filters_and_descending_order(pg_database: Database) -> None:
    ids = _seed_query_rows(pg_database)

    all_rows = query(pg_database)
    assert [row.id for row in all_rows] == [ids["t4"], ids["t3"], ids["t2"], ids["t1"]]
    assert all(isinstance(row, AuditRecord) for row in all_rows)

    by_actor = query(pg_database, actor_username="  ADMIN ")
    assert [row.id for row in by_actor] == [ids["t4"], ids["t3"], ids["t1"]]

    by_action = query(pg_database, action="login")
    assert [row.id for row in by_action] == [ids["t4"], ids["t1"]]

    by_result = query(pg_database, result="success")
    assert [row.id for row in by_result] == [ids["t3"], ids["t2"], ids["t1"]]

    by_range = query(
        pg_database,
        occurred_from=datetime(2026, 11, 18, 10, 0, tzinfo=UTC),
        occurred_to=datetime(2026, 11, 18, 11, 0, tzinfo=UTC),
    )
    assert [row.id for row in by_range] == [ids["t3"], ids["t2"]]


def test_query_does_not_modify_data(pg_database: Database) -> None:
    _seed_query_rows(pg_database)
    before = _count(pg_database, "audit_log")

    query(pg_database, limit=1000)

    assert _count(pg_database, "audit_log") == before


def test_query_default_limit_is_200_and_max_is_1000(pg_database: Database) -> None:
    with pg_database.transaction() as connection:
        for index in range(205):
            write_in_transaction(
                connection,
                AuditEntry(
                    action="login",
                    result="success",
                    actor_username="admin",
                    actor_account_id=None,
                    occurred_at=FIXED + timedelta(seconds=index),
                ),
            )

    assert len(query(pg_database)) == 200
    assert len(query(pg_database, limit=1000)) == 205


@pytest.mark.parametrize("limit", [0, -1, 1001, 1.5, "10", None, True])
def test_query_rejects_invalid_limit(pg_database: Database, limit: object) -> None:
    with pytest.raises(ValueError):
        query(pg_database, limit=limit)  # type: ignore[arg-type]


def test_query_rejects_naive_bounds_and_unknown_catalogue(pg_database: Database) -> None:
    with pytest.raises(ValueError):
        query(pg_database, occurred_from=datetime(2026, 11, 18, 10, 0))
    with pytest.raises(ValueError):
        query(pg_database, occurred_to=datetime(2026, 11, 18, 10, 0))
    with pytest.raises(ValueError):
        query(pg_database, action="export_all")
    with pytest.raises(ValueError):
        query(pg_database, result="ok")


# ---------------------------------------------------------------------------
# 8. purge_older_than: strict cutoff, returns count, leaves other tables alone
# ---------------------------------------------------------------------------


def test_purge_deletes_only_rows_older_than_retention(
    pg_database: Database,
) -> None:
    account_id = _make_account(pg_database)
    with pg_database.transaction() as connection:
        connection.execute(
            """
            INSERT INTO sessions (
                token_hash, account_id, csrf_token, absolute_expires_at
            ) VALUES (%s, %s, %s, now() + interval '8 hours')
            """,
            ("hash-1", account_id, "csrf-1"),
        )
        connection.execute(
            """
            INSERT INTO login_attempts (username, account_id, success)
            VALUES (%s, %s, %s)
            """,
            ("admin", account_id, False),
        )

    cutoff = datetime(2025, 11, 18, 10, 0, tzinfo=UTC)
    older = write(
        _valid_entry(occurred_at=cutoff - timedelta(seconds=1)), pg_database
    )
    boundary = write(_valid_entry(occurred_at=cutoff), pg_database)
    recent = write(
        _valid_entry(occurred_at=datetime(2026, 1, 1, tzinfo=UTC)), pg_database
    )

    users_before = _count(pg_database, "users")
    sessions_before = _count(pg_database, "sessions")
    attempts_before = _count(pg_database, "login_attempts")

    deleted = purge_older_than(
        pg_database, retention_days=365, now=FIXED
    )

    assert deleted == 1
    remaining = {row.id for row in query(pg_database, limit=1000)}
    assert remaining == {boundary, recent}
    assert older not in remaining
    assert _count(pg_database, "users") == users_before
    assert _count(pg_database, "sessions") == sessions_before
    assert _count(pg_database, "login_attempts") == attempts_before


@pytest.mark.parametrize("retention_days", [0, -1, 1.5, "365", None, True])
def test_purge_rejects_invalid_retention_days(
    pg_database: Database, retention_days: object
) -> None:
    audit_id = write(_valid_entry(occurred_at=FIXED), pg_database)

    with pytest.raises(ValueError):
        purge_older_than(
            pg_database,
            retention_days=retention_days,  # type: ignore[arg-type]
            now=FIXED,
        )

    assert _count(pg_database, "audit_log") == 1
    assert _row(pg_database, audit_id)["id"] == audit_id


def test_purge_rejects_naive_now(pg_database: Database) -> None:
    write(_valid_entry(occurred_at=FIXED), pg_database)

    with pytest.raises(ValueError):
        purge_older_than(pg_database, now=datetime(2026, 11, 18, 10, 0))

    assert _count(pg_database, "audit_log") == 1


# ---------------------------------------------------------------------------
# 9. RNF-9: a known instant is stored and read as the same UTC instant
# ---------------------------------------------------------------------------


def test_known_instant_is_stored_and_queried_as_utc(pg_database: Database) -> None:
    local = datetime(2026, 11, 18, 5, 0, 0, tzinfo=timezone(timedelta(hours=-5)))
    expected = datetime(2026, 11, 18, 10, 0, 0, tzinfo=UTC)

    entry = _valid_entry(occurred_at=local)
    assert entry.occurred_at == expected
    assert entry.occurred_at.utcoffset() == timedelta(0)

    audit_id = write(entry, pg_database)
    stored = _row(pg_database, audit_id)
    assert stored["occurred_at"] == expected
    assert stored["occurred_at"].utcoffset() == timedelta(0)

    rows = query(
        pg_database,
        occurred_from=expected,
        occurred_to=expected,
    )
    assert [row.id for row in rows] == [audit_id]
    assert rows[0].occurred_at == expected


# ---------------------------------------------------------------------------
# 10. RNF-7: no secret or PII in logs or error messages
# ---------------------------------------------------------------------------


def test_no_secret_or_pii_in_logs_or_error_messages(
    pg_database: Database,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)

    password = "ClaveSecreta-2026"
    password_hash = "scrypt$deadbeef$cafebabe"
    session_token = "session-token-abc123"
    csrf_token = "csrf-token-xyz789"

    # Validation errors never echo the rejected value.
    error_messages: list[str] = []
    for overrides in ({"action": password}, {"reason": password_hash}):
        with pytest.raises(ValueError) as excinfo:
            _valid_entry(**overrides)
        error_messages.append(str(excinfo.value))

    # A normal write logs nothing sensitive.
    write(_valid_entry(), pg_database)

    # A best-effort failure logs only the action/actor/reason and class name,
    # never the exception message that could carry a SQL value.
    def _fail_audit(*args: object, **kwargs: object) -> int:
        raise RuntimeError(f"{password} {password_hash} {session_token} {csrf_token}")

    monkeypatch.setattr(audit_service, "insert_audit", _fail_audit)
    assert (
        write_best_effort(_valid_entry(reason="persistence_unavailable"), pg_database)
        is None
    )

    for secret in (password, password_hash, session_token, csrf_token):
        assert secret not in caplog.text
        for message in error_messages:
            assert secret not in message
