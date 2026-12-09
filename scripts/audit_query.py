"""Read-only technical audit query for Spec 020 (T21).

Runs ``audit_service.query`` to inspect ``audit_log`` by UTC range, actor,
action and result. It never inserts, updates or deletes anything (no purge, no
``touch``); it only reads the closed audit schema and prints the matching rows.

Usage::

    python -m scripts.audit_query --from 2026-01-01T00:00:00Z \\
        --to 2026-12-31T23:59:59Z --action LOGIN --result success --limit 200

``--limit`` defaults to 200 and is capped at 1000 by the service. Time bounds
are inclusive and must be timezone-aware (naive values are rejected, RNF-9).
Output contains only audit fields (no password, hash, token, DSN or session
data).
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from typing import Sequence

from consultorio.config import Config
from consultorio.persistence.database import Database, DatabaseTarget
from consultorio.services import audit_service

EXIT_OK: int = 0
EXIT_ERROR: int = 1

DEFAULT_LIMIT: int = 200
MAX_LIMIT: int = 1000


def _parse_instant(value: str) -> datetime:
    """Parse an ISO-8601 instant; ``audit_service`` rejects naive values."""
    try:
        return datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(
            "--from/--to deben ser instantes ISO-8601, por ejemplo "
            "2026-01-01T00:00:00Z."
        ) from exc


def run_query(
    database: Database,
    *,
    occurred_from: datetime | None = None,
    occurred_to: datetime | None = None,
    actor: str | None = None,
    action: str | None = None,
    result: str | None = None,
    limit: int = DEFAULT_LIMIT,
) -> list[audit_service.AuditRecord]:
    """Run the read-only query, validating ``limit`` before touching the DB."""
    if (
        isinstance(limit, bool)
        or not isinstance(limit, int)
        or limit < 1
        or limit > MAX_LIMIT
    ):
        raise ValueError(f"limit debe ser un entero entre 1 y {MAX_LIMIT}.")
    return audit_service.query(
        database,
        occurred_from=occurred_from,
        occurred_to=occurred_to,
        actor_username=actor,
        action=action,
        result=result,
        limit=limit,
    )


def _print_rows(rows: Sequence[audit_service.AuditRecord]) -> None:
    print(f"Auditoría: {len(rows)} fila(s).")
    for row in rows:
        resource = ""
        if row.resource_type is not None:
            resource = row.resource_type
            if row.resource_id is not None:
                resource = f"{resource}:{row.resource_id}"
        reason = "" if row.reason is None else row.reason
        print(
            f"{row.occurred_at.isoformat()}\t"
            f"{row.actor_username}\t"
            f"{row.action}\t"
            f"{row.result}\t"
            f"{resource}\t"
            f"{reason}"
        )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m scripts.audit_query",
        description="Consulta técnica de auditoría (solo lectura).",
    )
    parser.add_argument(
        "--from",
        dest="occurred_from",
        type=_parse_instant,
        default=None,
        help="Instante inicial UTC inclusive (ISO-8601).",
    )
    parser.add_argument(
        "--to",
        dest="occurred_to",
        type=_parse_instant,
        default=None,
        help="Instante final UTC inclusive (ISO-8601).",
    )
    parser.add_argument("--actor", default=None, help="Usuario actor exacto.")
    parser.add_argument("--action", default=None, help="Acción del catálogo.")
    parser.add_argument("--result", default=None, help="Resultado del catálogo.")
    parser.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_LIMIT,
        help=f"Máximo de filas (por defecto {DEFAULT_LIMIT}, máximo {MAX_LIMIT}).",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    database: Database | None = None,
) -> int:
    """CLI entry point. Read-only; returns the process exit code.

    ``database`` is injectable for the T21 tests. Errors print a safe message
    (never the DSN) and return a non-zero code.
    """
    parser = _build_parser()
    args = parser.parse_args(argv)

    target_database = database
    if target_database is None:
        target_database = Database(DatabaseTarget.from_config(Config))

    try:
        rows = run_query(
            target_database,
            occurred_from=args.occurred_from,
            occurred_to=args.occurred_to,
            actor=args.actor,
            action=args.action,
            result=args.result,
            limit=args.limit,
        )
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(f"ERROR: la consulta falló ({type(exc).__name__}).", file=sys.stderr)
        return EXIT_ERROR

    _print_rows(rows)
    return EXIT_OK


if __name__ == "__main__":  # pragma: no cover - manual invocation
    raise SystemExit(main())
