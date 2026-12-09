"""T21 technical-query tests (Spec 020).

The read-only query (``scripts.audit_query`` over ``audit_service.query``) is
validated against a real PostgreSQL schema. No mocks, no ``skip``/``xfail``.
The tests prove that filtering works, that the limit is enforced and that the
query never modifies ``audit_log``/``login_attempts``/``sessions``.
"""

from datetime import UTC, datetime, timedelta

import pytest

from consultorio.persistence.database import Database, DatabaseTarget
from consultorio.services import audit_service
from consultorio.services.audit_service import AuditEntry
from scripts import audit_query

NOW = datetime(2026, 11, 18, 10, 0, 0, tzinfo=UTC)


@pytest.fixture()
def pg_database(pg_target: DatabaseTarget) -> Database:
    database = Database(pg_target)
    database.ensure_schema()
    return database


def _write(
    database: Database,
    occurred_at: datetime,
    *,
    actor: str = "admin",
    action: str = "login",
    result: str = "success",
) -> None:
    audit_service.write(
        AuditEntry(
            action=action,
            result=result,
            actor_username=actor,
            actor_account_id=None,
            occurred_at=occurred_at,
        ),
        database,
    )


def _seed(database: Database) -> None:
    _write(database, NOW - timedelta(days=3), actor="admin", action="login")
    _write(
        database,
        NOW - timedelta(days=2),
        actor="admin",
        action="logout",
        result="success",
    )
    _write(
        database,
        NOW - timedelta(days=1),
        actor="operator",
        action="agenda_view",
        result="denied",
    )
    _write(
        database,
        NOW,
        actor="operator",
        action="access_denied",
        result="denied",
    )


def _snapshot(database: Database) -> list[tuple]:
    with database.connection() as connection:
        rows = connection.execute(
            "SELECT * FROM audit_log ORDER BY id"
        ).fetchall()
    return [tuple(row.values()) for row in rows]


def _count(database: Database, table: str) -> int:
    with database.connection() as connection:
        row = connection.execute(
            f"SELECT count(*) AS total FROM {table}"
        ).fetchone()
    return int(row["total"])


def test_query_returns_all_rows_newest_first(pg_database):
    _seed(pg_database)

    rows = audit_query.run_query(pg_database)

    assert len(rows) == 4
    assert [row.occurred_at for row in rows] == sorted(
        (row.occurred_at for row in rows), reverse=True
    )
    assert rows[0].actor_username == "operator"
    assert rows[0].action == "access_denied"


def test_query_filters_by_inclusive_range(pg_database):
    _seed(pg_database)

    rows = audit_query.run_query(
        pg_database,
        occurred_from=NOW - timedelta(days=2),
        occurred_to=NOW,
    )

    assert {row.action for row in rows} == {
        "logout",
        "agenda_view",
        "access_denied",
    }


def test_query_filters_by_actor_action_and_result(pg_database):
    _seed(pg_database)

    assert {
        row.action
        for row in audit_query.run_query(pg_database, actor="OPERATOR")
    } == {"agenda_view", "access_denied"}
    assert {
        row.actor_username
        for row in audit_query.run_query(pg_database, action="logout")
    } == {"admin"}
    assert {
        row.action
        for row in audit_query.run_query(pg_database, result="denied")
    } == {"agenda_view", "access_denied"}


def test_query_is_read_only(pg_database):
    _seed(pg_database)
    before = _snapshot(pg_database)
    login_before = _count(pg_database, "login_attempts")
    session_before = _count(pg_database, "sessions")

    audit_query.run_query(pg_database, actor="admin", limit=1)

    assert _snapshot(pg_database) == before
    assert _count(pg_database, "login_attempts") == login_before
    assert _count(pg_database, "sessions") == session_before


def test_query_default_limit_is_200(pg_database):
    assert audit_query.DEFAULT_LIMIT == 200
    assert audit_query.MAX_LIMIT == 1000


def test_query_rejects_out_of_range_limit_before_touching_db(pg_database):
    _seed(pg_database)
    before = _snapshot(pg_database)

    for bad in (0, -1, 1001):
        with pytest.raises(ValueError):
            audit_query.run_query(pg_database, limit=bad)

    assert _snapshot(pg_database) == before


def test_query_rejects_naive_instants(pg_database):
    with pytest.raises(ValueError):
        audit_query.run_query(
            pg_database, occurred_from=datetime(2026, 11, 18, 10, 0, 0)
        )


def test_query_rejects_unknown_action_and_result(pg_database):
    with pytest.raises(ValueError):
        audit_query.run_query(pg_database, action="not_an_action")
    with pytest.raises(ValueError):
        audit_query.run_query(pg_database, result="not_a_result")


def test_main_prints_rows_and_exits_0(pg_database, capsys):
    _seed(pg_database)

    code = audit_query.main(
        ["--from", "2026-11-17T00:00:00Z", "--to", "2026-11-18T23:59:59Z"],
        database=pg_database,
    )

    out = capsys.readouterr().out
    assert code == 0
    assert "Auditoría: 2 fila(s)." in out
    assert "agenda_view" in out
    assert "access_denied" in out


def test_main_filters_by_actor_and_limit(pg_database, capsys):
    _seed(pg_database)

    code = audit_query.main(
        ["--actor", "operator", "--limit", "1"], database=pg_database
    )

    out = capsys.readouterr().out
    assert code == 0
    assert "Auditoría: 1 fila(s)." in out


def test_main_invalid_arguments_exit_1_without_query(pg_database, capsys):
    _seed(pg_database)

    code = audit_query.main(["--limit", "1001"], database=pg_database)
    assert code == audit_query.EXIT_ERROR == 1
    assert "limit" in capsys.readouterr().err

    code = audit_query.main(
        ["--action", "not_an_action"], database=pg_database
    )
    assert code == 1
    assert "catálogo" in capsys.readouterr().err


def test_main_does_not_leak_credentials(pg_database, capsys):
    _seed(pg_database)
    audit_query.main([], database=pg_database)
    out = capsys.readouterr().out

    assert "postgresql://" not in out
    assert "hash" not in out
    assert "csrf" not in out


def test_main_rejects_naive_cli_instant(pg_database, capsys):
    # ``datetime.fromisoformat`` accepts a naive value; the service must reject
    # it (RNF-9) and the CLI must return a non-zero code.
    code = audit_query.main(
        ["--from", "2026-11-17T00:00:00"], database=pg_database
    )
    assert code == 1
    assert "zona horaria" in capsys.readouterr().err
