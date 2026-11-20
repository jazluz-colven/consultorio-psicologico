"""Schema tests for Spec 020 (T5): accounts and sessions.

Covers:
* TC-020-003 — steps 5 and 6 are additive/idempotent: running the bootstrap a
  second time over existing data keeps the rows and does not duplicate the
  ``schema_migrations`` markers (final schema versions ``[1..9]``).
* TC-020-004 (T5 part) — ``users_role_check`` rejects any role outside
  ``administrator``/``psychologist`` and accepts both approved roles.
* TC-020-005 — ``users_username_lower_key`` rejects case-only duplicates,
  ``sessions.token_hash`` rejects duplicate hashes and the FK rejects a session
  whose account does not exist.

Everything runs against a real PostgreSQL schema provided by ``pg_target``
(``TEST_DATABASE_URL`` is mandatory; no ``skip``/``xfail``, no DB mocks). The
``audit_log`` half of TC-020-004 belongs to T6 and is completed there.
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
    # Final schema (steps 7, 8 and 9, owned by T6).
    "login_attempts_pkey",
    "login_attempts_window_idx",
    "audit_log_pkey",
    "audit_log_occurred_idx",
    "audit_log_actor_idx",
    "audit_log_resource_idx",
}
EXPECTED_MIGRATION_VERSIONS = [1, 2, 3, 4, 5, 6, 7, 8, 9]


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


def _insert_session(
    connection: Any,
    account_id: int,
    token_hash: str = "token-hash",
    csrf_token: str = "csrf-token",
) -> int:
    row = connection.execute(
        """
        INSERT INTO sessions (
            token_hash, account_id, csrf_token, absolute_expires_at
        )
        VALUES (%s, %s, %s, now() + interval '8 hours')
        RETURNING id
        """,
        (token_hash, account_id, csrf_token),
    ).fetchone()
    return row["id"]


# ---------------------------------------------------------------------------
# TC-020-003 — idempotent steps 5 and 6 over existing data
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
        _insert_session(connection, account_id)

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
    assert _count(url, schema, "sessions") == 1

    with second.connection() as connection:
        account = connection.execute(
            "SELECT username, role FROM users"
        ).fetchone()
        session = connection.execute(
            "SELECT token_hash, account_id FROM sessions"
        ).fetchone()
    assert account == {"username": "admin", "role": "administrator"}
    assert session == {"token_hash": "token-hash", "account_id": account_id}

    # ON CONFLICT DO NOTHING: each version appears exactly once.
    assert _migration_versions(url, schema) == EXPECTED_MIGRATION_VERSIONS
    assert _fetch(
        url,
        "SELECT count(*) FROM information_schema.tables "
        "WHERE table_schema = %s",
        (schema,),
    )[0][0] == len(EXPECTED_TABLES)


# ---------------------------------------------------------------------------
# TC-020-004 (T5 part) — role catalogue enforced by PostgreSQL
# ---------------------------------------------------------------------------


def test_tc_020_004_role_check_accepts_both_roles_and_rejects_unknown(
    pg_target: DatabaseTarget,
) -> None:
    import psycopg.errors as pg_errors

    database = Database(pg_target)
    database.ensure_schema()

    with database.transaction() as connection:
        _insert_user(connection, username="admin", role="administrator")
        _insert_user(connection, username="psicologa", role="psychologist")

    with database.connection() as connection:
        roles = {
            row["role"]
            for row in connection.execute("SELECT role FROM users").fetchall()
        }
    assert roles == {"administrator", "psychologist"}

    for invalid_role in ("admin", "owner", "Administrator", ""):
        with pytest.raises(pg_errors.CheckViolation) as excinfo:
            with database.transaction() as connection:
                _insert_user(
                    connection,
                    username=f"bad-{invalid_role or 'empty'}",
                    role=invalid_role,
                )
        assert excinfo.value.diag.constraint_name == "users_role_check"

    # The rejected rows never persisted.
    assert _count(database.target.dsn, database.target.schema, "users") == 2


# ---------------------------------------------------------------------------
# TC-020-005 — unique username (case-insensitive), unique token hash and FK
# ---------------------------------------------------------------------------


def test_tc_020_005_username_unique_is_case_insensitive(
    pg_target: DatabaseTarget,
) -> None:
    import psycopg.errors as pg_errors

    database = Database(pg_target)
    database.ensure_schema()

    with database.transaction() as connection:
        _insert_user(connection, username="Admin")

    for duplicate in ("admin", "ADMIN", "aDmIn"):
        with pytest.raises(pg_errors.UniqueViolation) as excinfo:
            with database.transaction() as connection:
                _insert_user(connection, username=duplicate)
        assert excinfo.value.diag.constraint_name == "users_username_lower_key"

    assert _count(database.target.dsn, database.target.schema, "users") == 1


def test_tc_020_005_token_hash_unique_and_fk_to_users(
    pg_target: DatabaseTarget,
) -> None:
    import psycopg.errors as pg_errors

    database = Database(pg_target)
    database.ensure_schema()

    with database.transaction() as connection:
        account_id = _insert_user(connection)
        _insert_session(connection, account_id, token_hash="same-hash")

    with pytest.raises(pg_errors.UniqueViolation) as excinfo:
        with database.transaction() as connection:
            _insert_session(connection, account_id, token_hash="same-hash")
    assert excinfo.value.diag.constraint_name == "sessions_token_hash_key"

    with pytest.raises(pg_errors.ForeignKeyViolation) as excinfo:
        with database.transaction() as connection:
            _insert_session(connection, 999999, token_hash="other-hash")
    assert excinfo.value.diag.constraint_name == "sessions_account_id_fkey"

    assert _count(database.target.dsn, database.target.schema, "sessions") == 1


# ---------------------------------------------------------------------------
# Catalog contract: tables, columns, defaults, checks, indexes and FK
# ---------------------------------------------------------------------------


def test_tc_020_schema_catalog_columns_defaults_and_constraints(
    pg_target: DatabaseTarget,
) -> None:
    url, schema = pg_target.dsn, pg_target.schema
    assert url is not None and schema is not None

    database = Database(pg_target)
    database.ensure_schema()

    assert {"users", "sessions"}.issubset(_table_names(url, schema))

    # -- users -------------------------------------------------------------
    users = _columns(url, schema, "users")
    assert list(users) == [
        "id",
        "username",
        "role",
        "password_hash",
        "must_change_password",
        "password_changed_at",
        "created_at",
        "updated_at",
    ]
    assert users["id"]["data_type"] == "bigint"
    assert users["username"]["data_type"] == "text"
    assert users["username"]["is_nullable"] == "NO"
    assert users["role"]["data_type"] == "text"
    assert users["role"]["is_nullable"] == "NO"
    assert users["password_hash"]["data_type"] == "text"
    assert users["password_hash"]["is_nullable"] == "NO"
    assert users["must_change_password"]["data_type"] == "boolean"
    assert users["must_change_password"]["is_nullable"] == "NO"
    assert "true" in users["must_change_password"]["column_default"].lower()
    assert users["password_changed_at"]["data_type"] == (
        "timestamp with time zone"
    )
    assert users["password_changed_at"]["is_nullable"] == "YES"
    for column in ("created_at", "updated_at"):
        assert users[column]["data_type"] == "timestamp with time zone"
        assert users[column]["is_nullable"] == "NO"
        assert "now()" in users[column]["column_default"]

    # -- sessions ----------------------------------------------------------
    sessions = _columns(url, schema, "sessions")
    assert list(sessions) == [
        "id",
        "token_hash",
        "account_id",
        "csrf_token",
        "created_at",
        "last_seen_at",
        "absolute_expires_at",
        "revoked_at",
    ]
    assert sessions["id"]["data_type"] == "bigint"
    assert sessions["token_hash"]["data_type"] == "text"
    assert sessions["token_hash"]["is_nullable"] == "NO"
    assert sessions["account_id"]["data_type"] == "bigint"
    assert sessions["account_id"]["is_nullable"] == "NO"
    assert sessions["csrf_token"]["data_type"] == "text"
    assert sessions["csrf_token"]["is_nullable"] == "NO"
    for column in ("created_at", "last_seen_at"):
        assert sessions[column]["data_type"] == "timestamp with time zone"
        assert sessions[column]["is_nullable"] == "NO"
        assert "now()" in sessions[column]["column_default"]
    assert sessions["absolute_expires_at"]["data_type"] == (
        "timestamp with time zone"
    )
    assert sessions["absolute_expires_at"]["is_nullable"] == "NO"
    assert sessions["absolute_expires_at"]["column_default"] is None
    assert sessions["revoked_at"]["data_type"] == "timestamp with time zone"
    assert sessions["revoked_at"]["is_nullable"] == "YES"
    assert sessions["revoked_at"]["column_default"] is None

    # -- CHECK users_role_check -------------------------------------------
    checks = _fetch(
        url,
        """
        SELECT conname, pg_get_constraintdef(c.oid)
        FROM pg_constraint AS c
        JOIN pg_class AS t ON t.oid = c.conrelid
        JOIN pg_namespace AS n ON n.oid = t.relnamespace
        WHERE n.nspname = %s AND t.relname = 'users' AND c.contype = 'c'
        """,
        (schema,),
    )
    assert len(checks) == 1
    check_name, check_definition = checks[0]
    assert check_name == "users_role_check"
    assert "administrator" in check_definition
    assert "psychologist" in check_definition

    # -- FK sessions.account_id -> users(id) -------------------------------
    foreign_keys = _fetch(
        url,
        """
        SELECT conname, r.relname
        FROM pg_constraint AS c
        JOIN pg_class AS t ON t.oid = c.conrelid
        JOIN pg_namespace AS n ON n.oid = t.relnamespace
        JOIN pg_class AS r ON r.oid = c.confrelid
        WHERE n.nspname = %s AND t.relname = 'sessions' AND c.contype = 'f'
        """,
        (schema,),
    )
    assert len(foreign_keys) == 1
    fk_name, fk_target = foreign_keys[0]
    assert fk_name == "sessions_account_id_fkey"
    assert fk_target == "users"

    # -- indexes -----------------------------------------------------------
    users_indexes = _index_defs(url, schema, "users")
    assert users_indexes["users_pkey"].startswith("CREATE UNIQUE INDEX")
    assert "(id)" in users_indexes["users_pkey"]
    lower_index = users_indexes["users_username_lower_key"]
    assert lower_index.startswith("CREATE UNIQUE INDEX")
    assert "lower(username)" in lower_index

    sessions_indexes = _index_defs(url, schema, "sessions")
    assert sessions_indexes["sessions_pkey"].startswith("CREATE UNIQUE INDEX")
    assert "(id)" in sessions_indexes["sessions_pkey"]
    token_index = sessions_indexes["sessions_token_hash_key"]
    assert token_index.startswith("CREATE UNIQUE INDEX")
    assert "(token_hash)" in token_index
    account_index = sessions_indexes["sessions_account_idx"]
    assert account_index.startswith("CREATE INDEX")
    assert "(account_id)" in account_index
    expires_index = sessions_indexes["sessions_absolute_expires_idx"]
    assert expires_index.startswith("CREATE INDEX")
    assert "(absolute_expires_at)" in expires_index


def test_tc_020_schema_column_defaults_behave_at_insert_time(
    pg_target: DatabaseTarget,
) -> None:
    import psycopg.errors as pg_errors

    database = Database(pg_target)
    database.ensure_schema()

    with database.transaction() as connection:
        account_id = _insert_user(connection)
        account = connection.execute(
            """
            SELECT must_change_password, password_changed_at,
                   created_at, updated_at
            FROM users WHERE id = %s
            """,
            (account_id,),
        ).fetchone()
        session = connection.execute(
            """
            INSERT INTO sessions (
                token_hash, account_id, csrf_token, absolute_expires_at
            )
            VALUES (%s, %s, %s, now() + interval '8 hours')
            RETURNING created_at, last_seen_at, revoked_at
            """,
            ("defaults-hash", account_id, "csrf"),
        ).fetchone()

    assert account["must_change_password"] is True
    assert account["password_changed_at"] is None
    assert account["created_at"] is not None
    assert account["updated_at"] is not None
    assert session["created_at"] is not None
    assert session["last_seen_at"] is not None
    assert session["revoked_at"] is None

    # ``absolute_expires_at`` has no default: the caller must always set it.
    with pytest.raises(pg_errors.NotNullViolation) as excinfo:
        with database.transaction() as connection:
            connection.execute(
                """
                INSERT INTO sessions (token_hash, account_id, csrf_token)
                VALUES (%s, %s, %s)
                """,
                ("missing-expiry", account_id, "csrf"),
            )
    assert excinfo.value.diag.column_name == "absolute_expires_at"
