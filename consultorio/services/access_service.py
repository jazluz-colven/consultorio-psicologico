"""Account provisioning and manual reset for Spec 020 (T8).

This service composes the T7 account repository, the T3 password policy and
the T6 audit table into two operations that an operator invokes from a script,
never from HTTP:

* ``provision_account`` creates one account with exactly one approved role,
  a scrypt hash, ``must_change_password=TRUE`` and an
  ``account_provisioned/success`` audit row.
* ``reset_password`` installs a new temporary password, keeps the mandatory
  change flag, revokes **every** active session of the account (D13) and
  audits ``password_reset/success``.

Both operations are fail-closed: they run in a single PostgreSQL transaction
and the audit insert is part of it. If the audit insert fails, the whole
operation rolls back and the exception propagates (RF-22). Passwords and hashes
are never logged (RNF-7), and no account is created at import or startup.

T16 adds ``change_password``: it validates the current password, the
confirmation and the new-password policy at once; on success it updates the
hash, clears ``must_change_password``, rotates the current session token and
audits ``password_change/success`` in **one** transaction. Any violation is
audited as ``password_change/failure`` with ``reason='validation_error'`` and
changes nothing.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from consultorio.errors import AuditUnavailable
from consultorio.persistence.access_repository import (
    Account,
    DatabaseResource,
    get_by_username,
    insert_account_in_transaction,
    insert_audit,
    normalize_username,
    revoke_all_sessions_in_transaction,
    transaction_scope,
    update_password_in_transaction,
)
from consultorio.services import access_time, audit_service
from consultorio.services.audit_service import AuditEntry
from consultorio.services.password_service import (
    hash_password,
    validate_password,
    verify_password,
)
from consultorio.services.session_service import (
    CreatedSession,
    rotate_in_transaction,
)

ROLE_ADMINISTRATOR: str = "administrator"
ROLE_PSYCHOLOGIST: str = "psychologist"
ROLES: frozenset[str] = frozenset({ROLE_ADMINISTRATOR, ROLE_PSYCHOLOGIST})

# Stable result codes (never user-facing text; the web layer owns messages).
INVALID_ROLE: str = "invalid_role"
ACCOUNT_EXISTS: str = "account_exists"
INVALID_PASSWORD: str = "invalid_password"
ACCOUNT_NOT_FOUND: str = "account_not_found"

# Forced password change outcomes (T16). ``CHANGE_INVALID`` carries every
# policy/credential violation in ``ChangePasswordResult.violations``.
CHANGE_SUCCESS: str = "success"
CHANGE_INVALID: str = "invalid"
CHANGE_SESSION_EXPIRED: str = "session_expired"

# Stable violation codes for the web layer; the policy codes are reused from
# ``password_service`` so the web maps exactly one catalogue.
INVALID_CURRENT_PASSWORD: str = "invalid_current"
PASSWORD_MISMATCH: str = "mismatch"


class _DuplicateAccount(Exception):
    """Internal marker for a unique-username conflict; never leaks or logs."""


def _is_unique_violation(error: BaseException) -> bool:
    """Return ``True`` only for PostgreSQL ``UniqueViolation``.

    The driver is imported lazily, like ``persistence.database``, so importing
    this service does not require libpq. Other integrity or driver errors are
    not reclassified: they keep propagating and the transaction rolls back.
    """
    try:
        from psycopg import errors as pg_errors
    except ImportError:  # pragma: no cover - depends on local libpq
        return False
    return isinstance(error, pg_errors.UniqueViolation)


def provision_account(
    username: str,
    role: str,
    temporary_password: str,
    database: DatabaseResource,
) -> Account | str:
    """Create an account with a temporary password or return a stable code.

    Returns the new ``Account`` on success. Returns ``INVALID_ROLE`` when the
    role is not exactly ``administrator``/``psychologist``, ``INVALID_PASSWORD``
    when the temporary password violates the policy, and ``ACCOUNT_EXISTS``
    when the unique ``lower(username)`` index rejects the insert. Duplicates
    are not overwritten and are not audited; only a successful provisioning is
    audited, inside the same transaction as the insert.
    """
    if role not in ROLES:
        return INVALID_ROLE

    normalized = normalize_username(username)
    if validate_password(temporary_password, normalized):
        return INVALID_PASSWORD

    password_hash = hash_password(temporary_password)

    try:
        with transaction_scope(database) as connection:
            try:
                account = insert_account_in_transaction(
                    connection,
                    normalized,
                    role,
                    password_hash,
                    must_change_password=True,
                )
            except Exception as exc:
                if _is_unique_violation(exc):
                    raise _DuplicateAccount from exc
                raise
            insert_audit(
                connection,
                actor_account_id=account.id,
                actor_username=account.username,
                action="account_provisioned",
                result="success",
                reason="provisioning",
            )
    except _DuplicateAccount:
        return ACCOUNT_EXISTS

    return account


def reset_password(
    username: str,
    temporary_password: str,
    database: DatabaseResource,
) -> Account | str:
    """Reset an account to a new temporary password and revoke its sessions.

    Returns the updated ``Account`` on success, ``ACCOUNT_NOT_FOUND`` when the
    account does not exist (or disappears before the update) and
    ``INVALID_PASSWORD`` when the policy fails, including reusing the previous
    password through ``previous_hash``. A successful reset keeps
    ``must_change_password=TRUE``, clears ``password_changed_at``, revokes every
    active session of that account and writes ``password_reset/success`` in the
    same transaction. Failed validations and a missing account are not audited.
    """
    normalized = normalize_username(username)
    account = get_by_username(normalized, database)
    if account is None:
        return ACCOUNT_NOT_FOUND

    if validate_password(
        temporary_password,
        normalized,
        previous_hash=account.password_hash,
    ):
        return INVALID_PASSWORD

    password_hash = hash_password(temporary_password)

    with transaction_scope(database) as connection:
        updated = update_password_in_transaction(
            connection,
            account.id,
            password_hash,
            must_change_password=True,
            password_changed_at=None,
        )
        if updated is None:
            return ACCOUNT_NOT_FOUND
        revoke_all_sessions_in_transaction(connection, account.id)
        insert_audit(
            connection,
            actor_account_id=account.id,
            actor_username=account.username,
            action="password_reset",
            result="success",
            reason="manual_reset",
        )

    return updated


@dataclass(frozen=True)
class ChangePasswordResult:
    """Immutable outcome of the forced password change (T16).

    ``violations`` lists every rejected rule at once (plan §3.2/§3.3) using the
    stable codes from ``password_service`` plus ``invalid_current`` and
    ``mismatch``; the web layer owns the visible messages. ``session`` is only
    present on success and carries the rotated token (excluded from ``repr``).
    """

    outcome: str
    violations: tuple[str, ...] = ()
    session: CreatedSession | None = None


class _SessionNoLongerValid(Exception):
    """Internal marker: the current session could not be rotated (T16)."""


def _change_audit_entry(
    *,
    result: str,
    account: Account,
    reason: str | None,
    occurred_at: datetime,
) -> AuditEntry:
    """Build the closed ``password_change`` audit entry (no secrets)."""
    return AuditEntry(
        action="password_change",
        result=result,
        actor_username=account.username,
        actor_account_id=account.id,
        reason=reason,
        occurred_at=occurred_at,
    )


def _write_change_audit_in_transaction(
    connection: Any,
    *,
    result: str,
    account: Account,
    reason: str | None,
    occurred_at: datetime,
) -> None:
    """Write the ``password_change`` audit row on the caller's transaction.

    A failing insert is translated to ``AuditUnavailable`` so the surrounding
    transaction rolls back the password update and the rotation; no success is
    reported without its audit row (RF-22). The original exception is preserved
    as ``__cause__`` and its message is never logged here.
    """
    entry = _change_audit_entry(
        result=result,
        account=account,
        reason=reason,
        occurred_at=occurred_at,
    )
    try:
        audit_service.write_in_transaction(connection, entry)
    except Exception as exc:  # noqa: BLE001 - translate audit outage
        raise AuditUnavailable("La auditoría no está disponible.") from exc


def _write_change_failure_audit(
    *,
    account: Account,
    occurred_at: datetime,
    database: DatabaseResource,
) -> None:
    """Audit a rejected change (``password_change/failure``).

    Validation failures have no business effect, so the row is written in its
    own transaction with the strict ``write`` mode (plan §8.2). A failing audit
    is translated to ``AuditUnavailable`` (RF-22) so the web layer can answer
    ``503`` instead of reporting a result it could not record.
    """
    entry = _change_audit_entry(
        result="failure",
        account=account,
        reason="validation_error",
        occurred_at=occurred_at,
    )
    try:
        audit_service.write(entry, database)
    except Exception as exc:  # noqa: BLE001 - translate audit outage
        raise AuditUnavailable("La auditoría no está disponible.") from exc


def change_password(
    account: Account,
    session_token_hash: str,
    current_password: str,
    new_password: str,
    repeated_password: str,
    database: DatabaseResource,
    *,
    now: datetime | None = None,
) -> ChangePasswordResult:
    """Apply the forced password change for ``account`` (T16, RF-20, CL-13).

    The caller (the web layer) has already validated the session and the
    ``must_change_password`` flag. Every rule is evaluated and returned at once:
    the current password (``invalid_current``), the confirmation
    (``mismatch``) and the policy of the new password (``too_short``,
    ``same_as_username``, ``same_as_initial``). Any violation changes nothing
    and writes ``password_change/failure`` with ``reason='validation_error'``.

    On success the new hash, ``must_change_password=FALSE``,
    ``password_changed_at``, the rotation of the current session (new token and
    CSRF token, same session/account) and ``password_change/success`` are
    written in **one transaction**. If the session cannot be rotated, the
    password update is rolled back and ``CHANGE_SESSION_EXPIRED`` is returned
    with no audit row. If the audit insert fails, the whole transaction rolls
    back and ``AuditUnavailable`` propagates (RF-22); no partial change survives.
    Passwords, hashes and tokens are never logged (RNF-7).
    """
    instant = access_time.now_utc() if now is None else now

    current_value = current_password if isinstance(current_password, str) else ""
    new_value = new_password if isinstance(new_password, str) else ""
    repeated_value = (
        repeated_password if isinstance(repeated_password, str) else ""
    )

    violations: list[str] = []
    if not verify_password(current_value, account.password_hash):
        violations.append(INVALID_CURRENT_PASSWORD)
    if new_value != repeated_value:
        violations.append(PASSWORD_MISMATCH)
    violations.extend(
        validate_password(
            new_value,
            account.username,
            previous_hash=account.password_hash,
        )
    )

    if violations:
        _write_change_failure_audit(
            account=account,
            occurred_at=instant,
            database=database,
        )
        return ChangePasswordResult(
            outcome=CHANGE_INVALID,
            violations=tuple(violations),
        )

    new_hash = hash_password(new_value)

    try:
        with transaction_scope(database) as connection:
            updated = update_password_in_transaction(
                connection,
                account.id,
                new_hash,
                must_change_password=False,
                password_changed_at=instant,
            )
            if updated is None:
                raise _SessionNoLongerValid
            rotated = rotate_in_transaction(
                connection,
                session_token_hash,
                now=instant,
            )
            if rotated is None:
                raise _SessionNoLongerValid
            _write_change_audit_in_transaction(
                connection,
                result="success",
                account=updated,
                reason=None,
                occurred_at=instant,
            )
    except _SessionNoLongerValid:
        return ChangePasswordResult(outcome=CHANGE_SESSION_EXPIRED)

    return ChangePasswordResult(outcome=CHANGE_SUCCESS, session=rotated)
