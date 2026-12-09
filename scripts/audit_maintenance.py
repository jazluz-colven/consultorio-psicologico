"""Audit/login/session maintenance routine for Spec 020 (T21).

This is an operational script, not part of the Flask app. It applies the
retention policy of plan §11 in a deliberate order:

1. ``audit_log`` older than the configured retention (365 days by default,
   ``AUDIT_RETENTION_DAYS``);
2. ``login_attempts`` older than 30 days;
3. expired/revoked sessions older than one day (the same rule used at login).

Safety rules implemented here (T21 acceptance criteria):

* A real purge **requires** ``--confirm-backup``; without it the script exits
  with code 2 *before touching the database*.
* ``--dry-run`` reports how many rows each step would delete without running
  any ``DELETE`` and does not require a backup.
* The three steps use the same injected UTC instant, so the cutoffs are
  consistent.
* Invalid ``--retention-days``/``--batch-size`` values are rejected and the
  script exits with code 1 without deleting anything.
* No password, hash, token, DSN or username is printed; only aggregate counts.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from datetime import datetime
from typing import Sequence

from consultorio.config import Config
from consultorio.persistence.database import Database, DatabaseTarget
from consultorio.services import access_time, audit_service, login_service, session_service

EXIT_OK: int = 0
EXIT_ERROR: int = 1
EXIT_BACKUP_REQUIRED: int = 2

_BACKUP_REQUIRED_MESSAGE = (
    "La purga real exige --confirm-backup (copia de seguridad "
    "verificada). Use --dry-run para previsualizar sin borrar."
)


@dataclass(frozen=True)
class MaintenanceReport:
    """Aggregate result of one maintenance run (no sensitive data)."""

    dry_run: bool
    backup_confirmed: bool
    audit_retention_days: int
    login_retention_days: int
    session_retention_days: int
    audit_rows: int
    login_rows: int
    session_rows: int

    @property
    def total_rows(self) -> int:
        return self.audit_rows + self.login_rows + self.session_rows


def run_maintenance(
    database: Database,
    *,
    now: datetime | None = None,
    dry_run: bool = False,
    audit_retention_days: int | None = None,
    batch_size: int | None = None,
    backup_confirmed: bool = False,
) -> MaintenanceReport:
    """Run the three retention steps and return their aggregate counts.

    The backup guard runs **before** any purge: a real run without
    ``backup_confirmed`` raises ``PermissionError`` and deletes nothing. All
    steps share ``now`` (default ``access_time.now_utc()``) so the cutoffs use
    the same instant. ``audit_retention_days=None`` uses
    ``Config.AUDIT_RETENTION_DAYS`` (365 by default).
    """
    if not dry_run and not backup_confirmed:
        raise PermissionError(_BACKUP_REQUIRED_MESSAGE)

    instant = access_time.now_utc() if now is None else now
    retention = (
        Config.AUDIT_RETENTION_DAYS if audit_retention_days is None else audit_retention_days
    )

    audit_rows = audit_service.purge_older_than(
        database,
        retention_days=retention,
        now=instant,
        batch_size=batch_size,
        dry_run=dry_run,
    )
    login_rows = login_service.purge_older_than(
        database,
        retention_days=login_service.LOGIN_ATTEMPT_RETENTION_DAYS,
        now=instant,
        dry_run=dry_run,
    )
    session_rows = session_service.delete_expired(
        database,
        now=instant,
        dry_run=dry_run,
    )

    return MaintenanceReport(
        dry_run=dry_run,
        backup_confirmed=backup_confirmed,
        audit_retention_days=retention,
        login_retention_days=login_service.LOGIN_ATTEMPT_RETENTION_DAYS,
        session_retention_days=session_service.SESSION_CLEANUP_RETENTION_DAYS,
        audit_rows=audit_rows,
        login_rows=login_rows,
        session_rows=session_rows,
    )


def _print_report(report: MaintenanceReport) -> None:
    mode = (
        "DRY-RUN (no se borra nada)"
        if report.dry_run
        else "PURGA REAL (copia de seguridad confirmada)"
    )
    verb = "se borrarían" if report.dry_run else "borradas"
    print("Mantenimiento de auditoría (Spec 020 / T21)")
    print(f"Modo: {mode}")
    print(
        f"Auditoría > {report.audit_retention_days} días: "
        f"{report.audit_rows} filas {verb}."
    )
    print(
        f"Intentos de acceso > {report.login_retention_days} días: "
        f"{report.login_rows} filas {verb}."
    )
    print(
        f"Sesiones expiradas/revocadas > {report.session_retention_days} día(s): "
        f"{report.session_rows} filas {verb}."
    )
    print(f"Total: {report.total_rows} filas {verb}.")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m scripts.audit_maintenance",
        description=(
            "Aplica la retención de auditoría (365 días por defecto), intentos "
            "de acceso (30 días) y sesiones expiradas (1 día)."
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Cuenta las filas que se borrarían sin ejecutar ningún DELETE.",
    )
    parser.add_argument(
        "--confirm-backup",
        action="store_true",
        help="Confirma que existe una copia de seguridad; obligatorio para purgar de verdad.",
    )
    parser.add_argument(
        "--retention-days",
        type=int,
        default=None,
        help="Días de retención de auditoría (por defecto AUDIT_RETENTION_DAYS, 365).",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=None,
        help="Borra la auditoría en lotes de este tamaño (por defecto, un solo DELETE).",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    database: Database | None = None,
) -> int:
    """CLI entry point. Returns the process exit code.

    ``database`` is injectable for the T21 tests; the CLI builds it from
    ``Config`` when omitted. Errors print a safe message (never the DSN) and
    return a non-zero code. A missing backup confirmation returns code 2
    **before** the database is built, ``ensure_schema`` runs or any connection
    is opened. ``--dry-run`` never requires a backup.
    """
    parser = _build_parser()
    args = parser.parse_args(argv)

    # Backup gate first: a real purge without a confirmed backup must not
    # construct the Database, apply the schema or open any connection.
    if not args.dry_run and not args.confirm_backup:
        print(f"ERROR: {_BACKUP_REQUIRED_MESSAGE}", file=sys.stderr)
        return EXIT_BACKUP_REQUIRED

    target_database = database
    if target_database is None:
        target_database = Database(DatabaseTarget.from_config(Config))

    try:
        if database is None:
            target_database.ensure_schema()
        report = run_maintenance(
            target_database,
            dry_run=args.dry_run,
            audit_retention_days=args.retention_days,
            batch_size=args.batch_size,
            backup_confirmed=args.confirm_backup,
        )
    except PermissionError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_BACKUP_REQUIRED
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(
            f"ERROR: la rutina de mantenimiento falló ({type(exc).__name__}).",
            file=sys.stderr,
        )
        return EXIT_ERROR

    _print_report(report)
    return EXIT_OK


if __name__ == "__main__":  # pragma: no cover - manual invocation
    raise SystemExit(main())
