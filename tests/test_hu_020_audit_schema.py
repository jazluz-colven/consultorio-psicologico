"""Schema tests for Spec 020 (T6): login attempts and audit log.

Covers:
* TC-020-003 — steps 7, 8 and 9 are additive/idempotent: running the bootstrap
  a second time over existing accounts, attempts and audit rows keeps the rows
  and does not duplicate the ``schema_migrations`` markers (versions
  ``[1..9]``).
* TC-020-004 — the ``action`` and ``result`` catalogues are enforced by
  PostgreSQL through ``audit_log_action_check`` and ``audit_log_result_check``.

It also checks the catalog contract (tables, columns, types, nullability,
defaults, optional FKs and the four indexes) against a real PostgreSQL schema
provided by ``pg_target`` (``TEST_DATABASE_URL`` is mandatory; no
``skip``/``xfail``, no DB mocks).
"""

from typing import Any

import pytest

from consultorio.persistence.database import Database, DatabaseTarget

EXPECTED_TABLES = {
    "appointments",
    "automation_events",
    "schema_migrations",
    "users",
    "sessions",
    "login_attempts",
    "audit_log",
}
EXPECTED_INDEXES = {
    "appointments_pkey",
    "automation_events_event_id_key",
    "automation_events_pkey",
    "schema_migrations_pkey",
    "ux_appointments_slot_open",
    "users_pkey",
    "users_username_lower_key",
    "sessions_pkey",
    "sessions_token_hash_key",
    "sessions_account_idx",
    "sessions_absolute_expires_idx",
    "login_attempts_pkey",
    "login_attempts_window_idx",
    "audit_log_pkey",
    "audit_log_occurred_idx",
    "audit_log_actor_idx",
    "audit_log_resource_idx",
}
EXPECTED_MIGRATION_VERSIONS = [1, 2, 3, 4, 5, 6, 7, 8, 9]

AUDIT_ACTIONS = (
    "login",
    "logout",
    "password_change",
    "account_provisioned",
    "password_reset",
    "agenda_view",
    "appointment_detail",
    "appointment_cancel",
    "appointment_reschedule",
    "access_denied",
)
AUDIT_RESULTS = ("success", "denied", "failure", "partial", "pending")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _fetch(url: str, query: Any, params: tuple[Any, ...] = ()) -> list[tuple]:
    import psycopg

    with psycopg.connect(url, connect_timeout=5) as connection:
        return connection.execute(query, params).fetchall()


def _table_names(url: str, schema: str) -> set[str]:
    rows = _fetch(
        url,
        """
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = %s
        """,
        (schema,),
    )
    return {row[0] for row in rows}


def _index_names(url: str, schema: str) -> set[str]:
    rows = _fetch(
        url,
        "SELECT indexname FROM pg_indexes WHERE schemaname = %s",
        (schema,),
    )
    return {row[0] for row in rows}


def _columns(url: str, schema: str, table: str) -> dict[str, dict[str, Any]]:
    rows = _fetch(
        url,
        """
        SELECT column_name, data_type, is_nullable, column_default
        FROM information_schema.columns
        WHERE table_schema = %s AND table_name = %s
        ORDER BY ordinal_position
        """,
        (schema, table),
    )
    return {
        row[0]: {
            "data_type": row[1],
            "is_nullable": row[2],
            "column_default": row[3],
        }
        for row in rows
    }


def _index_defs(url: str, schema: str, table: str) -> dict[str, str]:
    rows = _fetch(
        url,
        """
        SELECT indexname, indexdef
        FROM pg_indexes
        WHERE schemaname = %s AND tablename = %s
        """,
        (schema, table),
    )
    return {row[0]: row[1] for row in rows}


def _count(url: str, schema: str, table: str) -> int:
    from psycopg import sql

    query = sql.SQL("SELECT count(*) FROM {}.{}").format(
        sql.Identifier(schema), sql.Identifier(table)
    )
    return int(_fetch(url, query)[0][0])


def _migration_versions(url: str, schema: str) -> list[int]:
    from psycopg import sql

    query = sql.SQL(
        "SELECT version FROM {}.schema_migrations ORDER BY version"
    ).format(sql.Identifier(schema))
    return [int(row[0]) for row in _fetch(url, query)]


def _insert_user(
    connection: Any,
    username: str = "admin",
    role: str = "administrator",
    password_hash: str = "hash-not-a-real-password",
) -> int:
    row = connection.execute(
        """
        INSERT INTO users (username, role, password_hash)
        VALUES (%s, %s, %s)
        RETURNING id
        """,
        (username, role, password_hash),
    ).fetchone()
    return row["id"]


def _insert_attempt(
    connection: Any,
    username: str = "admin",
    account_id: int | None = None,
    success: bool = False,
) -> int:
    row = connection.execute(
        """
        INSERT INTO login_attempts (username, account_id, success)
        VALUES (%s, %s, %s)
        RETURNING id
        """,
        (username, account_id, success),
    ).fetchone()
    return row["id"]


def _insert_audit(
    connection: Any,
    action: str = "login",
    result: str = "success",
    actor_username: str = "admin",
    actor_account_id: int | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    reason: str | None = None,
) -> int:
    row = connection.execute(
        """
        INSERT INTO audit_log (
            actor_account_id, actor_username, action, result,
            resource_type, resource_id, reason
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            actor_account_id,
            actor_username,
            action,
            result,
            resource_type,
            resource_id,
            reason,
        ),
    ).fetchone()
    return row["id"]


def _foreign_keys(url: str, schema: str, table: str) -> list[tuple[str, str]]:
    return _fetch(
        url,
        """
        SELECT c.conname, r.relname
        FROM pg_constraint AS c
        JOIN pg_class AS t ON t.oid = c.conrelid
        JOIN pg_namespace AS n ON n.oid = t.relnamespace
        JOIN pg_class AS r ON r.oid = c.confrelid
        WHERE n.nspname = %s AND t.relname = %s AND c.contype = 'f'
        """,
        (schema, table),
    )


def _check_constraints(
    url: str, schema: str, table: str
) -> dict[str, str]:
    rows = _fetch(
        url,
        """
        SELECT c.conname, pg_get_constraintdef(c.oid)
        FROM pg_constraint AS c
        JOIN pg_class AS t ON t.oid = c.conrelid
        JOIN pg_namespace AS n ON n.oid = t.relnamespace
        WHERE n.nspname = %s AND t.relname = %s AND c.contype = 'c'
        """,
        (schema, table),
    )
    return {row[0]: row[1] for row in rows}


# ---------------------------------------------------------------------------
# TC-020-003 — double run over accounts, attempts and audit rows
# ---------------------------------------------------------------------------


def test_tc_020_003_double_run_is_idempotent_and_preserves_rows(
    pg_target: DatabaseTarget,
) -> None:
    url, schema = pg_target.dsn, pg_target.schema
    assert url is not None and schema is not None

    first = Database(pg_target)
    first.ensure_schema()
    with first.transaction() as connection:
        account_id = _insert_user(connection)
        _insert_attempt(connection, account_id=account_id, success=False)
        _insert_audit(
            connection,
            action="login",
            result="failure",
            actor_account_id=account_id,
        )

    tables_before = _table_names(url, schema)
    indexes_before = _index_names(url, schema)
    assert tables_before == EXPECTED_TABLES
    assert indexes_before == EXPECTED_INDEXES

    # A fresh instance resets the ready flag, so the whole batch really runs
    # again (steps 1..9, all IF NOT EXISTS).
    second = Database(pg_target)
    second.ensure_schema()

    assert _table_names(url, schema) == tables_before
    assert _index_names(url, schema) == indexes_before
    assert _count(url, schema, "users") == 1
    assert _count(url, schema, "login_attempts") == 1
    assert _count(url, schema, "audit_log") == 1

    with second.connection() as connection:
        attempt = connection.execute(
            "SELECT username, account_id, success FROM login_attempts"
        ).fetchone()
        audit = connection.execute(
            "SELECT actor_account_id, actor_username, action, result "
            "FROM audit_log"
        ).fetchone()
    assert attempt == {
        "username": "admin",
        "account_id": account_id,
        "success": False,
    }
    assert audit == {
        "actor_account_id": account_id,
        "actor_username": "admin",
        "action": "login",
        "result": "failure",
    }

    # ON CONFLICT DO NOTHING: each version appears exactly once.
    assert _migration_versions(url, schema) == EXPECTED_MIGRATION_VERSIONS


# ---------------------------------------------------------------------------
# TC-020-004 — action and result catalogues enforced by PostgreSQL
# ---------------------------------------------------------------------------


def test_tc_020_004_action_catalogue_is_enforced_by_postgres(
    pg_target: DatabaseTarget,
) -> None:
    import psycopg.errors as pg_errors

    database = Database(pg_target)
    database.ensure_schema()

    with database.transaction() as connection:
        for action in AUDIT_ACTIONS:
            _insert_audit(
                connection,
                action=action,
                result="success",
                actor_username="admin",
                resource_type="appointment" if action.startswith(
                    "appointment_"
                ) else None,
                resource_id="42" if action.startswith(
                    "appointment_"
                ) else None,
            )

    with database.connection() as connection:
        stored = {
            row["action"]
            for row in connection.execute(
                "SELECT action FROM audit_log"
            ).fetchall()
        }
    assert stored == set(AUDIT_ACTIONS)

    for invalid_action in (
        "export_all",
        "Login",
        "appointment_create",
        "",
    ):
        with pytest.raises(pg_errors.CheckViolation) as excinfo:
            with database.transaction() as connection:
                _insert_audit(connection, action=invalid_action)
        assert excinfo.value.diag.constraint_name == "audit_log_action_check"

    assert _count(database.target.dsn, database.target.schema, "audit_log") == (
        len(AUDIT_ACTIONS)
    )


def test_tc_020_004_result_catalogue_is_enforced_by_postgres(
    pg_target: DatabaseTarget,
) -> None:
    import psycopg.errors as pg_errors

    database = Database(pg_target)
    database.ensure_schema()

    with database.transaction() as connection:
        for result in AUDIT_RESULTS:
            _insert_audit(
                connection,
                action="login",
                result=result,
                actor_username="admin",
            )

    with database.connection() as connection:
        stored = {
            row["result"]
            for row in connection.execute(
                "SELECT result FROM audit_log"
            ).fetchall()
        }
    assert stored == set(AUDIT_RESULTS)

    for invalid_result in ("ok", "Success", "error", ""):
        with pytest.raises(pg_errors.CheckViolation) as excinfo:
            with database.transaction() as connection:
                _insert_audit(connection, result=invalid_result)
        assert excinfo.value.diag.constraint_name == "audit_log_result_check"

    assert _count(database.target.dsn, database.target.schema, "audit_log") == (
        len(AUDIT_RESULTS)
    )


# ---------------------------------------------------------------------------
# Catalog contract: columns, defaults, checks, indexes and optional FKs
# ---------------------------------------------------------------------------


def test_tc_020_login_attempts_catalog_and_fk(
    pg_target: DatabaseTarget,
) -> None:
    import psycopg.errors as pg_errors

    url, schema = pg_target.dsn, pg_target.schema
    assert url is not None and schema is not None

    database = Database(pg_target)
    database.ensure_schema()

    columns = _columns(url, schema, "login_attempts")
    assert list(columns) == [
        "id",
        "username",
        "account_id",
        "attempted_at",
        "success",
    ]
    assert columns["id"]["data_type"] == "bigint"
    assert "nextval" in columns["id"]["column_default"]
    assert columns["username"]["data_type"] == "text"
    assert columns["username"]["is_nullable"] == "NO"
    assert columns["account_id"]["data_type"] == "bigint"
    assert columns["account_id"]["is_nullable"] == "YES"
    assert columns["account_id"]["column_default"] is None
    assert columns["attempted_at"]["data_type"] == "timestamp with time zone"
    assert columns["attempted_at"]["is_nullable"] == "NO"
    assert "now()" in columns["attempted_at"]["column_default"]
    assert columns["success"]["data_type"] == "boolean"
    assert columns["success"]["is_nullable"] == "NO"

    # Optional FK: NULL is accepted, an unknown account is not.
    with database.transaction() as connection:
        _insert_attempt(connection, username="unknown", account_id=None)

    with pytest.raises(pg_errors.ForeignKeyViolation) as excinfo:
        with database.transaction() as connection:
            _insert_attempt(connection, username="unknown", account_id=999999)
    assert excinfo.value.diag.constraint_name == "login_attempts_account_id_fkey"

    assert _foreign_keys(url, schema, "login_attempts") == [
        ("login_attempts_account_id_fkey", "users")
    ]

    indexes = _index_defs(url, schema, "login_attempts")
    assert indexes["login_attempts_pkey"].startswith("CREATE UNIQUE INDEX")
    assert "(id)" in indexes["login_attempts_pkey"]
    window = indexes["login_attempts_window_idx"]
    assert window.startswith("CREATE INDEX")
    assert "lower(username)" in window
    assert "attempted_at" in window

    assert _count(url, schema, "login_attempts") == 1


def test_tc_020_audit_log_catalog_and_fk(pg_target: DatabaseTarget) -> None:
    import psycopg.errors as pg_errors

    url, schema = pg_target.dsn, pg_target.schema
    assert url is not None and schema is not None

    database = Database(pg_target)
    database.ensure_schema()

    columns = _columns(url, schema, "audit_log")
    assert list(columns) == [
        "id",
        "occurred_at",
        "actor_account_id",
        "actor_username",
        "action",
        "result",
        "resource_type",
        "resource_id",
        "reason",
    ]
    assert columns["id"]["data_type"] == "bigint"
    assert "nextval" in columns["id"]["column_default"]
    assert columns["occurred_at"]["data_type"] == "timestamp with time zone"
    assert columns["occurred_at"]["is_nullable"] == "NO"
    assert "now()" in columns["occurred_at"]["column_default"]
    assert columns["actor_account_id"]["data_type"] == "bigint"
    assert columns["actor_account_id"]["is_nullable"] == "YES"
    assert columns["actor_account_id"]["column_default"] is None
    assert columns["actor_username"]["data_type"] == "text"
    assert columns["actor_username"]["is_nullable"] == "NO"
    assert columns["action"]["data_type"] == "text"
    assert columns["action"]["is_nullable"] == "NO"
    assert columns["result"]["data_type"] == "text"
    assert columns["result"]["is_nullable"] == "NO"
    for optional in ("resource_type", "resource_id", "reason"):
        assert columns[optional]["data_type"] == "text"
        assert columns[optional]["is_nullable"] == "YES"
        assert columns[optional]["column_default"] is None

    # Both CHECK constraints exist with their real names and catalogue values.
    checks = _check_constraints(url, schema, "audit_log")
    assert set(checks) == {
        "audit_log_action_check",
        "audit_log_result_check",
    }
    action_check = checks["audit_log_action_check"]
    for action in AUDIT_ACTIONS:
        assert action in action_check
    result_check = checks["audit_log_result_check"]
    for result in AUDIT_RESULTS:
        assert result in result_check

    # Optional FK: NULL is accepted, an unknown account is not.
    with database.transaction() as connection:
        _insert_audit(connection, actor_username="sistema", actor_account_id=None)

    with pytest.raises(pg_errors.ForeignKeyViolation) as excinfo:
        with database.transaction() as connection:
            _insert_audit(
                connection,
                actor_username="sistema",
                actor_account_id=999999,
            )
    assert excinfo.value.diag.constraint_name == "audit_log_actor_account_id_fkey"

    assert _foreign_keys(url, schema, "audit_log") == [
        ("audit_log_actor_account_id_fkey", "users")
    ]

    indexes = _index_defs(url, schema, "audit_log")
    assert indexes["audit_log_pkey"].startswith("CREATE UNIQUE INDEX")
    assert "(id)" in indexes["audit_log_pkey"]
    occurred = indexes["audit_log_occurred_idx"]
    assert occurred.startswith("CREATE INDEX")
    assert occurred.endswith("(occurred_at)")
    actor = indexes["audit_log_actor_idx"]
    assert actor.startswith("CREATE INDEX")
    assert "(actor_account_id, occurred_at)" in actor
    resource = indexes["audit_log_resource_idx"]
    assert resource.startswith("CREATE INDEX")
    assert "(resource_type, resource_id)" in resource

    assert _count(url, schema, "audit_log") == 1
