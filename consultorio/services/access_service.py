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
"""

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
from consultorio.services.password_service import (
    hash_password,
    validate_password,
)

ROLE_ADMINISTRATOR: str = "administrator"
ROLE_PSYCHOLOGIST: str = "psychologist"
ROLES: frozenset[str] = frozenset({ROLE_ADMINISTRATOR, ROLE_PSYCHOLOGIST})

# Stable result codes (never user-facing text; the web layer owns messages).
INVALID_ROLE: str = "invalid_role"
ACCOUNT_EXISTS: str = "account_exists"
INVALID_PASSWORD: str = "invalid_password"
ACCOUNT_NOT_FOUND: str = "account_not_found"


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
