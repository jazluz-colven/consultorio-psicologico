"""T21 maintenance-script tests (Spec 020).

Real PostgreSQL schema via ``pg_target`` (no mocks, no ``skip``/``xfail``). The
script is exercised through its public ``run_maintenance``/``main`` API and the
resulting rows are counted directly in PostgreSQL.

Covers the T21 acceptance criteria:

* a real purge without a confirmed backup deletes nothing and exits with 2;
* ``--dry-run`` reports the rows it would delete without running any DELETE;
* the three steps run against the same injected instant;
* invalid ``--retention-days``/``--batch-size`` are rejected without deleting;
* batching does not change the retained boundary;
* the default audit retention is 365 days and no sensitive data is printed.
"""

from datetime import UTC, datetime, timedelta

import pytest

from consultorio.persistence.access_repository import insert_account
from consultorio.persistence.database import Database, DatabaseTarget
from consultorio.services import audit_service, session_service
from consultorio.services.audit_service import AuditEntry
from scripts import audit_maintenance

NOW = datetime(2026, 11, 18, 10, 0, 0, tzinfo=UTC)


@pytest.fixture()
def pg_database(pg_target: DatabaseTarget) -> Database:
    database = Database(pg_target)
    database.ensure_schema()
    return database


def _count(database: Database, table: str) -> int:
    with database.connection() as connection:
        row = connection.execute(
            f"SELECT count(*) AS total FROM {table}"
        ).fetchone()
    return int(row["total"])


def _write_audit(database: Database, occurred_at: datetime) -> None:
    audit_service.write(
        AuditEntry(
            action="login",
            result="success",
            actor_username="admin",
            actor_account_id=None,
            occurred_at=occurred_at,
        ),
        database,
    )


def _seed_login_attempt(database: Database, attempted_at: datetime) -> None:
    with database.transaction() as connection:
        connection.execute(
            """
            INSERT INTO login_attempts (username, account_id, attempted_at, success)
            VALUES (%s, NULL, %s, %s)
            """,
            ("admin", attempted_at, False),
        )


def _seed_session(
    database: Database,
    account_id: int,
    *,
    token_hash: str,
    absolute_expires_at: datetime,
    revoked_at: datetime | None = None,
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
                "csrf-" + token_hash,
                NOW,
                NOW,
                absolute_expires_at,
                revoked_at,
            ),
        )


def _account_id(database: Database) -> int:
    return insert_account(
        "admin",
        "administrator",
        "hash-not-a-real-password",
        database,
        must_change_password=True,
    ).id


def _seed_all(database: Database) -> None:
    account_id = _account_id(database)
    # Audit: old (deletable), recent (kept) and exact boundary (kept).
    _write_audit(database, NOW - timedelta(days=400))
    _write_audit(database, NOW - timedelta(days=10))
    _write_audit(database, NOW - timedelta(days=365))
    # Login attempts: 31 days (deletable), 29 days (kept), 30-day boundary.
    _seed_login_attempt(database, NOW - timedelta(days=31))
    _seed_login_attempt(database, NOW - timedelta(days=29))
    _seed_login_attempt(database, NOW - timedelta(days=30))
    # Sessions: expired 2 days ago (deletable), 12 hours (kept), 1-day
    # boundary (kept) and revoked 2 days ago (deletable).
    _seed_session(
        database,
        account_id,
        token_hash="expired",
        absolute_expires_at=NOW - timedelta(days=2),
    )
    _seed_session(
        database,
        account_id,
        token_hash="recent",
        absolute_expires_at=NOW - timedelta(hours=12),
    )
    _seed_session(
        database,
        account_id,
        token_hash="boundary",
        absolute_expires_at=NOW - timedelta(days=1),
    )
    _seed_session(
        database,
        account_id,
        token_hash="revoked",
        absolute_expires_at=NOW + timedelta(days=1),
        revoked_at=NOW - timedelta(days=2),
    )


def test_real_purge_without_backup_raises_and_deletes_nothing(pg_database):
    _seed_all(pg_database)
    audit_before = _count(pg_database, "audit_log")
    login_before = _count(pg_database, "login_attempts")
    session_before = _count(pg_database, "sessions")

    with pytest.raises(PermissionError):
        audit_maintenance.run_maintenance(pg_database, now=NOW)

    assert _count(pg_database, "audit_log") == audit_before
    assert _count(pg_database, "login_attempts") == login_before
    assert _count(pg_database, "sessions") == session_before


def test_main_without_backup_exits_2_and_deletes_nothing(pg_database, capsys):
    _seed_all(pg_database)
    audit_before = _count(pg_database, "audit_log")

    code = audit_maintenance.main(
        ["--retention-days", "1"], database=pg_database
    )

    assert code == audit_maintenance.EXIT_BACKUP_REQUIRED == 2
    assert _count(pg_database, "audit_log") == audit_before
    assert "--confirm-backup" in capsys.readouterr().err


def test_dry_run_reports_counts_without_deleting(pg_database, capsys):
    _seed_all(pg_database)
    audit_before = _count(pg_database, "audit_log")
    login_before = _count(pg_database, "login_attempts")
    session_before = _count(pg_database, "sessions")

    report = audit_maintenance.run_maintenance(
        pg_database, now=NOW, dry_run=True
    )

    assert report.dry_run is True
    assert report.audit_rows == 1
    assert report.login_rows == 1
    assert report.session_rows == 2
    assert _count(pg_database, "audit_log") == audit_before
    assert _count(pg_database, "login_attempts") == login_before
    assert _count(pg_database, "sessions") == session_before

    code = audit_maintenance.main(["--dry-run"], database=pg_database)
    out = capsys.readouterr().out
    assert code == 0
    assert "DRY-RUN" in out
    assert "no se borra nada" in out


def test_dry_run_does_not_require_backup(pg_database):
    _seed_all(pg_database)
    report = audit_maintenance.run_maintenance(
        pg_database, now=NOW, dry_run=True, backup_confirmed=False
    )
    assert report.total_rows == 4


def test_real_purge_with_backup_deletes_only_old_rows(pg_database):
    _seed_all(pg_database)

    report = audit_maintenance.run_maintenance(
        pg_database, now=NOW, backup_confirmed=True
    )

    assert report.dry_run is False
    assert report.audit_rows == 1
    assert report.login_rows == 1
    assert report.session_rows == 2
    # Remaining: recent + exact 365-day audit boundary.
    assert _count(pg_database, "audit_log") == 2
    # Remaining: 29 days + exact 30-day boundary.
    assert _count(pg_database, "login_attempts") == 2
    # Remaining: 12 hours + exact 1-day boundary.
    assert _count(pg_database, "sessions") == 2


def test_real_purge_defaults_to_365_days(pg_database):
    _write_audit(pg_database, NOW - timedelta(days=366))
    _write_audit(pg_database, NOW - timedelta(days=364))

    report = audit_maintenance.run_maintenance(
        pg_database, now=NOW, backup_confirmed=True
    )

    assert report.audit_retention_days == 365
    assert _count(pg_database, "audit_log") == 1
    with pg_database.connection() as connection:
        occurred = connection.execute(
            "SELECT occurred_at FROM audit_log"
        ).fetchone()["occurred_at"]
    assert occurred == NOW - timedelta(days=364)


def test_main_real_purge_with_backup_exits_0(pg_database, capsys):
    # ``main`` uses the real clock; seed relative to it so the assertion is not
    # tied to the fixed NOW fixture of the other tests.
    real_now = datetime.now(UTC)
    _write_audit(pg_database, real_now - timedelta(days=400))
    _write_audit(pg_database, real_now - timedelta(days=1))

    code = audit_maintenance.main(
        ["--confirm-backup", "--retention-days", "365"],
        database=pg_database,
    )

    out = capsys.readouterr().out
    assert code == 0
    assert "PURGA REAL" in out
    assert _count(pg_database, "audit_log") == 1


def test_batching_deletes_all_old_rows_and_keeps_boundary(pg_database):
    for index in range(5):
        _write_audit(pg_database, NOW - timedelta(days=400 + index))
    _write_audit(pg_database, NOW - timedelta(days=365))
    _write_audit(pg_database, NOW - timedelta(days=1))

    report = audit_maintenance.run_maintenance(
        pg_database,
        now=NOW,
        backup_confirmed=True,
        batch_size=2,
    )

    assert report.audit_rows == 5
    assert _count(pg_database, "audit_log") == 2


@pytest.mark.parametrize("bad_retention", [0, -1])
def test_invalid_retention_deletes_nothing(pg_database, capsys, bad_retention):
    _seed_all(pg_database)
    audit_before = _count(pg_database, "audit_log")

    code = audit_maintenance.main(
        [
            "--confirm-backup",
            "--retention-days",
            str(bad_retention),
        ],
        database=pg_database,
    )

    assert code == audit_maintenance.EXIT_ERROR == 1
    assert _count(pg_database, "audit_log") == audit_before
    assert "retention_days" in capsys.readouterr().err


@pytest.mark.parametrize("bad_batch", [0, -1])
def test_invalid_batch_size_deletes_nothing(pg_database, capsys, bad_batch):
    _seed_all(pg_database)
    audit_before = _count(pg_database, "audit_log")

    code = audit_maintenance.main(
        ["--confirm-backup", "--batch-size", str(bad_batch)],
        database=pg_database,
    )

    assert code == audit_maintenance.EXIT_ERROR == 1
    assert _count(pg_database, "audit_log") == audit_before
    assert "batch_size" in capsys.readouterr().err


def test_report_is_safe_and_does_not_leak_credentials(pg_database, capsys):
    _seed_all(pg_database)
    audit_maintenance.main(["--dry-run"], database=pg_database)
    out = capsys.readouterr().out

    assert "postgresql://" not in out
    assert "hash-not-a-real-password" not in out
    assert "csrf-" not in out
    assert "admin" not in out


def test_maintenance_reuses_the_session_one_day_rule(pg_database):
    account_id = _account_id(pg_database)
    _seed_session(
        pg_database,
        account_id,
        token_hash="expired",
        absolute_expires_at=NOW - timedelta(days=2),
    )
    report = audit_maintenance.run_maintenance(
        pg_database, now=NOW, dry_run=True
    )
    assert report.session_rows == 1
    assert report.session_retention_days == session_service.SESSION_CLEANUP_RETENTION_DAYS


class _RecordingDatabase:
    """Injected sentinel that records any attempted database interaction."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def ensure_schema(self) -> None:
        self.calls.append("ensure_schema")

    def connection(self):
        self.calls.append("connection")
        raise AssertionError("no debe abrir una conexión sin copia confirmada")

    def transaction(self):
        self.calls.append("transaction")
        raise AssertionError("no debe abrir una transacción sin copia confirmada")


def test_cli_without_backup_does_not_touch_injected_database(capsys):
    recorder = _RecordingDatabase()

    code = audit_maintenance.main([], database=recorder)

    assert code == audit_maintenance.EXIT_BACKUP_REQUIRED == 2
    assert recorder.calls == []
    assert "--confirm-backup" in capsys.readouterr().err


def test_cli_without_backup_does_not_connect_without_dsn(monkeypatch, capsys):
    # The production path must return 2 before constructing/opening the
    # database. With an empty DSN, any ``ensure_schema`` would try to connect
    # and fail with a different exit code, so this catches the ordering defect
    # without mocking PostgreSQL.
    monkeypatch.setattr(audit_maintenance.Config, "DATABASE_URL", "")

    code = audit_maintenance.main([], database=None)

    assert code == audit_maintenance.EXIT_BACKUP_REQUIRED == 2
    assert "--confirm-backup" in capsys.readouterr().err
