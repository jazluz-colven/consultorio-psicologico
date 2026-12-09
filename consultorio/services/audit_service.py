"""Audit contract, writes, technical query and purge for Spec 020 (T12).

This module is the single entry point for the audit trail (plan §8). It owns the
contract and validation; the PostgreSQL SQL lives in
``persistence.access_repository``. There is no Flask, HTTP, template or route
here: the internal screens and the web integration belong to T13/T15/T18.

Three write modes share one closed contract (plan §8.2):

* ``write`` inserts and commits in its own transaction; any failure propagates
  so a mutable action can abort without partial effects (RF-22, CL-11).
* ``write_in_transaction`` inserts on the caller's connection/transaction and
  neither commits nor rolls back, so the business effect and its audit row are
  confirmed or discarded together.
* ``write_best_effort`` is for logout and internal reads: it captures the
  failure, logs a ``WARNING`` with action/actor/reason and the exception class,
  and returns ``None`` without blocking the operation (D8 not adopted).

``query`` is a read-only technical query (newest first, mandatory ``LIMIT``) and
``purge_older_than`` deletes only audit rows older than the retention cutoff.
No patient data is part of the schema: ``AuditEntry`` has no PII fields and the
frozen dataclass constructor rejects unknown keyword arguments (for example
``patient_name``), which is how "known PII" is rejected here. No password, hash,
token or CSRF value is ever logged (RNF-7).
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Mapping

from consultorio.errors import AuditUnavailable
from consultorio.persistence.access_repository import (
    DatabaseResource,
    count_audit_before,
    delete_audit_before,
    delete_audit_before_batch,
    insert_audit,
    normalize_username,
    query_audit,
    transaction_scope,
    update_audit_result,
)
from consultorio.services import access_time

logger = logging.getLogger(__name__)

# Closed catalogues mirrored from plan §2.2 / §8.1 and enforced again by the
# PostgreSQL CHECK constraints.
ACTIONS: frozenset[str] = frozenset(
    {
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
    }
)
RESULTS: frozenset[str] = frozenset(
    {"success", "denied", "failure", "partial", "pending"}
)
REASONS: frozenset[str] = frozenset(
    {
        "invalid_credentials",
        "blocked",
        "csrf_invalid",
        "session_expired",
        "role_denied",
        "must_change_password",
        "validation_error",
        "slot_taken",
        "not_found",
        "audit_unavailable",
        "persistence_unavailable",
        "create_failed",
        "manual_reset",
        "provisioning",
    }
)
RESOURCE_TYPES: frozenset[str] = frozenset({"appointment"})

#: Results a ``pending`` row may be closed with (Spec 020 T19, plan §8.3).
FINAL_RESULTS: frozenset[str] = frozenset({"success", "partial"})

DEFAULT_QUERY_LIMIT: int = 200
MAX_QUERY_LIMIT: int = 1000
DEFAULT_RETENTION_DAYS: int = 365


def _normalize_instant(value: datetime) -> datetime:
    """Return ``value`` as an aware UTC ``datetime``.

    Naive datetimes are rejected with ``ValueError`` so the audit trail can
    never mix time zones (RNF-9). The error message never echoes the value.
    """
    if not isinstance(value, datetime):
        raise ValueError("El instante de auditoría debe ser un datetime.")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(
            "El instante de auditoría debe incluir zona horaria (aware)."
        )
    return value.astimezone(UTC)


@dataclass(frozen=True)
class AuditEntry:
    """One audit event, validated at construction (plan §8.1).

    Every field belongs to the closed audit schema. There is no patient, phone,
    email or clinical field: passing an unknown keyword such as ``patient_name``
    is rejected by the generated ``__init__`` with ``TypeError``. ``occurred_at``
    defaults to ``access_time.now_utc()``; an aware instant is normalized to UTC
    and a naive one raises ``ValueError``. Error messages never echo values, so a
    mistyped sensitive string cannot leak through an exception (RNF-7).
    """

    action: str
    result: str
    actor_username: str
    actor_account_id: int | None
    resource_type: str | None = None
    resource_id: str | None = None
    reason: str | None = None
    occurred_at: datetime | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.action, str) or self.action not in ACTIONS:
            raise ValueError("action no pertenece al catálogo de auditoría.")
        if not isinstance(self.result, str) or self.result not in RESULTS:
            raise ValueError("result no pertenece al catálogo de auditoría.")
        if self.reason is not None and (
            not isinstance(self.reason, str) or self.reason not in REASONS
        ):
            raise ValueError("reason no pertenece al catálogo de auditoría.")
        if not isinstance(self.actor_username, str) or not (
            self.actor_username.strip()
        ):
            raise ValueError("actor_username es obligatorio y no puede estar vacío.")
        if self.actor_account_id is not None:
            if (
                isinstance(self.actor_account_id, bool)
                or not isinstance(self.actor_account_id, int)
                or self.actor_account_id <= 0
            ):
                raise ValueError(
                    "actor_account_id debe ser None o un entero positivo."
                )
        if self.resource_type is not None and (
            not isinstance(self.resource_type, str)
            or self.resource_type not in RESOURCE_TYPES
        ):
            raise ValueError("resource_type solo admite None o 'appointment'.")
        if self.resource_type is None and self.resource_id is not None:
            raise ValueError(
                "resource_id requiere resource_type='appointment'."
            )
        if self.resource_type is not None:
            if not isinstance(self.resource_id, str) or not (
                self.resource_id.strip()
            ):
                raise ValueError(
                    "resource_id es obligatorio cuando hay resource_type."
                )

        if self.occurred_at is None:
            object.__setattr__(self, "occurred_at", access_time.now_utc())
        else:
            object.__setattr__(
                self, "occurred_at", _normalize_instant(self.occurred_at)
            )


@dataclass(frozen=True)
class AuditRecord:
    """A stored audit row returned by the technical query (read-only)."""

    id: int
    occurred_at: datetime
    actor_account_id: int | None
    actor_username: str
    action: str
    result: str
    resource_type: str | None
    resource_id: str | None
    reason: str | None


def _to_record(row: Mapping[str, Any]) -> AuditRecord:
    return AuditRecord(
        id=int(row["id"]),
        occurred_at=row["occurred_at"],
        actor_account_id=row["actor_account_id"],
        actor_username=row["actor_username"],
        action=row["action"],
        result=row["result"],
        resource_type=row["resource_type"],
        resource_id=row["resource_id"],
        reason=row["reason"],
    )


def write(entry: AuditEntry, database: DatabaseResource) -> int:
    """Insert ``entry`` in its own transaction and return the new row id.

    Exactly one commit (or a full rollback) is performed by
    ``transaction_scope``. Any failure, including an unavailable database or a
    rejected insert, propagates unchanged so a mutable action can abort without
    partial effects (RF-22, CL-11). Never "success with a lost audit trail".
    """
    with transaction_scope(database) as connection:
        return insert_audit(
            connection,
            actor_account_id=entry.actor_account_id,
            actor_username=entry.actor_username,
            action=entry.action,
            result=entry.result,
            reason=entry.reason,
            resource_type=entry.resource_type,
            resource_id=entry.resource_id,
            occurred_at=entry.occurred_at,
        )


def write_in_transaction(connection: Any, entry: AuditEntry) -> int:
    """Insert ``entry`` on the caller's connection and return the new row id.

    The function neither commits nor rolls back: the surrounding transaction
    decides whether the business effect and its audit row are both confirmed or
    both discarded (plan §8.3, RF-22). A failing insert propagates so the
    caller's transaction can roll back.
    """
    return insert_audit(
        connection,
        actor_account_id=entry.actor_account_id,
        actor_username=entry.actor_username,
        action=entry.action,
        result=entry.result,
        reason=entry.reason,
        resource_type=entry.resource_type,
        resource_id=entry.resource_id,
        occurred_at=entry.occurred_at,
    )


def update_result(
    audit_id: int,
    *,
    result: str,
    reason: str | None = None,
    database: DatabaseResource,
) -> None:
    """Close an existing audit row with its final result (T19, plan §8.3).

    The reschedule flow writes a ``pending`` row before any effect and closes
    it in place with ``success`` or ``partial``. ``result`` must belong to the
    small final catalogue (``success``/``partial``), ``reason`` to the closed
    reason catalogue and ``audit_id`` to a positive integer; those are
    programming errors and raise ``ValueError``. An unknown id or a failing
    UPDATE raises :class:`AuditUnavailable` so the route answers ``503`` and
    the still-visible ``pending`` row is never hidden.
    """
    if (
        isinstance(audit_id, bool)
        or not isinstance(audit_id, int)
        or audit_id <= 0
    ):
        raise ValueError("audit_id debe ser un entero positivo.")
    if not isinstance(result, str) or result not in FINAL_RESULTS:
        raise ValueError("result final no pertenece al catálogo de auditoría.")
    if reason is not None and (
        not isinstance(reason, str) or reason not in REASONS
    ):
        raise ValueError("reason no pertenece al catálogo de auditoría.")

    try:
        updated = update_audit_result(audit_id, result, reason, database)
    except Exception as exc:  # noqa: BLE001 - translate audit outage
        raise AuditUnavailable("La auditoría no está disponible.") from exc
    if not updated:
        raise AuditUnavailable("No se pudo actualizar la auditoría.")


def write_best_effort(entry: AuditEntry, database: DatabaseResource) -> int | None:
    """Try to write ``entry`` without blocking the operation (D8 not adopted).

    Used by logout and by internal reads. A failure is captured, a ``WARNING``
    is logged with action, actor, reason and the exception **class name**, and
    ``None`` is returned. The exception message and traceback are deliberately
    not logged (no ``exc_info``) so a SQL value or sensitive datum cannot leak
    (RNF-7). The audit trail is best-effort here; mutable actions must use
    ``write``/``write_in_transaction`` instead.
    """
    try:
        return write(entry, database)
    except Exception as exc:  # noqa: BLE001 - best-effort must never propagate
        logger.warning(
            "Auditoría no registrada (best-effort): action=%s actor=%s "
            "reason=%s error=%s",
            entry.action,
            entry.actor_username,
            entry.reason,
            type(exc).__name__,
        )
        return None


def _validate_limit(limit: int) -> None:
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise ValueError("limit debe ser un entero entre 1 y 1000.")
    if limit < 1 or limit > MAX_QUERY_LIMIT:
        raise ValueError("limit debe estar entre 1 y 1000.")


def query(
    database: DatabaseResource,
    *,
    occurred_from: datetime | None = None,
    occurred_to: datetime | None = None,
    actor_username: str | None = None,
    action: str | None = None,
    result: str | None = None,
    limit: int = DEFAULT_QUERY_LIMIT,
) -> list[AuditRecord]:
    """Return audit rows matching the filters, newest first (plan §8.6).

    Read-only: it never modifies data. The time bounds are inclusive and must be
    aware (normalized to UTC, naive rejected). ``actor_username`` is normalized
    to the canonical stored form. ``action``/``result`` must belong to their
    catalogues. ``limit`` is mandatory at the SQL level, defaults to 200 and is
    capped at 1000; a non-integer or out-of-range value raises ``ValueError``
    before touching the database.
    """
    _validate_limit(limit)
    if action is not None and action not in ACTIONS:
        raise ValueError("action no pertenece al catálogo de auditoría.")
    if result is not None and result not in RESULTS:
        raise ValueError("result no pertenece al catálogo de auditoría.")

    if actor_username is not None:
        if not isinstance(actor_username, str) or not actor_username.strip():
            raise ValueError("actor_username no puede estar vacío.")
        actor_filter: str | None = normalize_username(actor_username)
    else:
        actor_filter = None

    from_utc = (
        _normalize_instant(occurred_from) if occurred_from is not None else None
    )
    to_utc = (
        _normalize_instant(occurred_to) if occurred_to is not None else None
    )

    rows = query_audit(
        database,
        occurred_from=from_utc,
        occurred_to=to_utc,
        actor_username=actor_filter,
        action=action,
        result=result,
        limit=limit,
    )
    return [_to_record(row) for row in rows]


def purge_older_than(
    database: DatabaseResource,
    *,
    retention_days: int = DEFAULT_RETENTION_DAYS,
    now: datetime | None = None,
    batch_size: int | None = None,
    dry_run: bool = False,
) -> int:
    """Delete audit rows older than ``retention_days`` and return the count.

    The cutoff is ``now - retention_days`` (default ``access_time.now_utc()``)
    and the comparison is strict, so a row exactly at the cutoff is retained.
    Only ``audit_log`` is affected: accounts, sessions and login attempts are
    untouched (RNF-8, plan §11). ``retention_days`` must be an integer ``>= 1``;
    a naive ``now`` is rejected. The purge is always by age, never by actor or
    result.

    ``dry_run=True`` returns the number of rows a real purge would delete
    **without executing any DELETE** (T21). ``batch_size`` (optional, integer
    ``>= 1``) deletes the oldest rows in short per-batch transactions instead of
    one long ``DELETE`` over a large table; the returned count and the retained
    boundary are identical to the single-statement mode. The backup
    requirement is an operational concern of the T21 script, not of this
    function.
    """
    if (
        isinstance(retention_days, bool)
        or not isinstance(retention_days, int)
        or retention_days < 1
    ):
        raise ValueError("retention_days debe ser un entero mayor o igual a 1.")
    if batch_size is not None and (
        isinstance(batch_size, bool)
        or not isinstance(batch_size, int)
        or batch_size < 1
    ):
        raise ValueError("batch_size debe ser None o un entero mayor o igual a 1.")

    instant = access_time.now_utc() if now is None else _normalize_instant(now)
    cutoff = instant - timedelta(days=retention_days)
    if dry_run:
        return count_audit_before(cutoff, database)
    if batch_size is None:
        return delete_audit_before(cutoff, database)

    deleted = 0
    while True:
        removed = delete_audit_before_batch(cutoff, batch_size, database)
        deleted += removed
        if removed < batch_size:
            return deleted
