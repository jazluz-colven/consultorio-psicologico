"""Data access for the Spec 020 access tables; no business rules.

This module owns the accounts slice (T7), the session helpers used for login,
validation, rotation, revocation and cleanup (T8/T9/T10), the login-attempt
helpers used by the lockout window (T14) and the audit insert shared by the
services (T8). Session rows store only the token hash and the CSRF token, never
the opaque token in clear.

The SQL is written in the PostgreSQL dialect (``%s`` placeholders,
``INSERT ... RETURNING id``, ``rowcount`` and named row access), without an ORM.
No user-facing messages and no HTTP concerns live here: uniqueness/role errors
from PostgreSQL propagate unchanged so the service layer can decide what to do.

The last parameter accepts a ``Database`` or a ``DatabaseTarget`` (plan D13).
``password_hash`` is required for authentication but excluded from ``repr`` so
it never leaks through logs or error messages (RNF-7).
"""

from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterator, Mapping

from consultorio.persistence.database import Database, DatabaseTarget

DatabaseResource = Database | DatabaseTarget

_ACCOUNT_COLUMNS = """
    id, username, role, password_hash, must_change_password,
    password_changed_at, created_at, updated_at
"""

_SESSION_COLUMNS = """
    id, token_hash, account_id, csrf_token, created_at, last_seen_at,
    absolute_expires_at, revoked_at
"""

_AUDIT_COLUMNS = """
    id, occurred_at, actor_account_id, actor_username, action, result,
    resource_type, resource_id, reason
"""


def normalize_username(value: str) -> str:
    """Return the canonical username used for storage and lookups.

    ``trim`` + ``lower`` matches the unique index on ``lower(username)``, so
    ``"  Admin "`` and ``"admin"`` are the same account (RF-2, CL-6).
    """
    return value.strip().lower()


@dataclass(frozen=True)
class Account:
    """A stored account; the hash is excluded from ``repr``/``str``."""

    id: int
    username: str
    role: str
    password_hash: str = field(repr=False)
    must_change_password: bool
    password_changed_at: datetime | None
    created_at: datetime
    updated_at: datetime


def _to_account(row: Mapping[str, Any]) -> Account:
    return Account(
        id=row["id"],
        username=row["username"],
        role=row["role"],
        password_hash=row["password_hash"],
        must_change_password=row["must_change_password"],
        password_changed_at=row["password_changed_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


@dataclass(frozen=True)
class Session:
    """A stored session; the token hash and CSRF token stay out of ``repr``.

    The opaque session token is never stored (only ``token_hash``), so this
    model cannot reconstruct the cookie (RF-4, RNF-7). ``revoked_at`` is
    ``None`` while the session is active (``sessions.revoked_at``).
    """

    id: int
    token_hash: str = field(repr=False)
    account_id: int
    csrf_token: str = field(repr=False)
    created_at: datetime
    last_seen_at: datetime
    absolute_expires_at: datetime
    revoked_at: datetime | None


def _to_session(row: Mapping[str, Any]) -> Session:
    return Session(
        id=row["id"],
        token_hash=row["token_hash"],
        account_id=row["account_id"],
        csrf_token=row["csrf_token"],
        created_at=row["created_at"],
        last_seen_at=row["last_seen_at"],
        absolute_expires_at=row["absolute_expires_at"],
        revoked_at=row["revoked_at"],
    )


def _database_for(resource: DatabaseResource) -> tuple[Database, bool]:
    """Return ``(database, owned)`` for a migrated resource.

    ``owned`` is ``True`` only when this repository created the ``Database``
    from a ``DatabaseTarget``. Such a temporary instance has no owner that will
    call ``close_request()`` at app-context teardown, so ``_scope`` closes it
    itself. A ``Database`` supplied by the caller is never closed here.
    """
    if isinstance(resource, Database):
        return resource, False
    return Database(resource), True


@contextmanager
def _scope(resource: DatabaseResource, *, write: bool) -> Iterator[Any]:
    """Yield a connection from the ``Database`` facade.

    ``Database``/``DatabaseTarget`` use the facade (lazy schema, request-scoped
    connection, one commit or full rollback).

    When the repository created the ``Database`` from a ``DatabaseTarget``, it
    closes that temporary instance with ``close_request()`` on every exit path,
    including exceptions. Inside a Flask app context ``connection()`` and
    ``transaction()`` keep the connection for app-context teardown, which would
    otherwise never run for an instance the app does not own. A ``Database``
    supplied by the caller is left untouched (its owner/teardown closes it).
    """
    database, owned = _database_for(resource)
    try:
        database.ensure_schema()
        manager = database.transaction() if write else database.connection()
        with manager as connection:
            yield connection
    finally:
        if owned:
            database.close_request()


@contextmanager
def transaction_scope(resource: DatabaseResource) -> Iterator[Any]:
    """Yield a write connection in a single commit-or-rollback transaction.

    T8 services compose several repository helpers (account insert/update,
    session revocation and audit insert) into one atomic operation without
    knowing about ``Database``/``DatabaseTarget``. The supplied ``Database`` is
    left open for its owner; a temporary instance created from a
    ``DatabaseTarget`` is closed on every exit path, exactly like ``_scope``.
    """
    with _scope(resource, write=True) as connection:
        yield connection


def _run(
    connection: Any,
    query: str,
    params: tuple[object, ...] = (),
) -> Any:
    return connection.execute(query, params)


def _fetch_account(
    connection: Any, account_id: int
) -> Account | None:
    row = _run(
        connection,
        f"SELECT {_ACCOUNT_COLUMNS} FROM users WHERE id = %s",
        (account_id,),
    ).fetchone()
    return _to_account(row) if row is not None else None


def _fetch_session(
    connection: Any, session_id: int
) -> Session | None:
    row = _run(
        connection,
        f"SELECT {_SESSION_COLUMNS} FROM sessions WHERE id = %s",
        (session_id,),
    ).fetchone()
    return _to_session(row) if row is not None else None


def get_by_username(
    username: str, database: DatabaseResource
) -> Account | None:
    """Return the account for ``username`` or ``None`` when it does not exist.

    The lookup normalizes ``username`` (trim + lower) and compares it with
    ``lower(username)``, so case and surrounding spaces never create a second
    match (RF-2, CL-6).
    """
    normalized = normalize_username(username)
    with _scope(database, write=False) as connection:
        row = _run(
            connection,
            f"""
            SELECT {_ACCOUNT_COLUMNS} FROM users
            WHERE lower(username) = %s
            """,
            (normalized,),
        ).fetchone()
    return _to_account(row) if row is not None else None


def get_by_id(account_id: int, database: DatabaseResource) -> Account | None:
    """Return the account for ``account_id`` or ``None`` when it does not exist."""
    with _scope(database, write=False) as connection:
        return _fetch_account(connection, account_id)


def insert_session_in_transaction(
    connection: Any,
    token_hash: str,
    account_id: int,
    csrf_token: str,
    *,
    created_at: datetime,
    last_seen_at: datetime,
    absolute_expires_at: datetime,
) -> Session:
    """Insert a session on an existing connection/transaction (T9).

    The caller passes the SHA-256 hash, never the opaque token, plus the three
    timestamps it computed with the injected clock. ``revoked_at`` starts as
    ``NULL``. A duplicate ``token_hash`` is rejected by PostgreSQL and the
    error propagates unchanged (T5 unique index; plan §2.3).
    """
    row = _run(
        connection,
        """
        INSERT INTO sessions (
            token_hash, account_id, csrf_token, created_at, last_seen_at,
            absolute_expires_at
        ) VALUES (%s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            token_hash,
            account_id,
            csrf_token,
            created_at,
            last_seen_at,
            absolute_expires_at,
        ),
    ).fetchone()
    created = _fetch_session(connection, int(row["id"]))
    if created is None:  # pragma: no cover - defensive
        raise RuntimeError("Session inserted but not found.")
    return created


def insert_session(
    token_hash: str,
    account_id: int,
    csrf_token: str,
    database: DatabaseResource,
    *,
    created_at: datetime,
    last_seen_at: datetime,
    absolute_expires_at: datetime,
) -> Session:
    """Insert a session in its own transaction and return the stored row.

    Public T9 wrapper over ``insert_session_in_transaction``: exactly one
    commit (or a full rollback) and, when the resource is a
    ``DatabaseTarget``, the temporary ``Database`` is closed on every path.
    """
    with transaction_scope(database) as connection:
        return insert_session_in_transaction(
            connection,
            token_hash,
            account_id,
            csrf_token,
            created_at=created_at,
            last_seen_at=last_seen_at,
            absolute_expires_at=absolute_expires_at,
        )


def find_by_token_hash(
    token_hash: str, database: DatabaseResource
) -> Session | None:
    """Return the session for ``token_hash`` or ``None`` when it is unknown.

    The lookup is read-only and never accepts a token in clear: the service
    hashes the cookie first (T9).
    """
    with _scope(database, write=False) as connection:
        row = _run(
            connection,
            f"SELECT {_SESSION_COLUMNS} FROM sessions WHERE token_hash = %s",
            (token_hash,),
        ).fetchone()
    return _to_session(row) if row is not None else None


def touch(
    session_id: int, seen_at: datetime, database: DatabaseResource
) -> bool:
    """Set ``last_seen_at = seen_at`` on an active, non-expired session (T9).

    Only rows with ``revoked_at IS NULL`` **and** ``absolute_expires_at >
    seen_at`` are updated, so neither a revoked nor an absolutely expired
    session can be refreshed. A session at the exact expiry instant
    (``absolute_expires_at = seen_at``) is not updated. Returns ``True`` only
    when exactly one row changed; an unknown, revoked or expired
    ``session_id`` returns ``False`` without a write.
    """
    with transaction_scope(database) as connection:
        cursor = _run(
            connection,
            """
            UPDATE sessions
               SET last_seen_at = %s
             WHERE id = %s
               AND revoked_at IS NULL
               AND absolute_expires_at > %s
            """,
            (seen_at, session_id, seen_at),
        )
        return cursor.rowcount == 1


def rotate_session_in_transaction(
    connection: Any,
    old_token_hash: str,
    new_token_hash: str,
    new_csrf_token: str,
    *,
    now: datetime,
) -> Session | None:
    """Rotate a session in one atomic ``UPDATE ... RETURNING`` (T10).

    Replaces the token hash and CSRF token and refreshes ``last_seen_at`` only
    when the old hash identifies a session that is neither revoked nor
    absolutely expired at ``now`` (``absolute_expires_at > now``). ``id``,
    ``account_id``, ``created_at`` and ``absolute_expires_at`` are preserved.
    Returns the updated ``Session`` or ``None`` when no row matched; in that
    case the old token stays valid and nothing is written.

    If the follow-up read cannot find the row that was just updated, it raises
    ``RuntimeError`` instead of returning ``None``: the surrounding transaction
    then rolls back the ``UPDATE``, so the "nothing is written" contract also
    holds on a read failure (same defensive pattern as
    ``insert_session_in_transaction``).
    """
    row = _run(
        connection,
        """
        UPDATE sessions
           SET token_hash = %s,
               csrf_token = %s,
               last_seen_at = %s
         WHERE token_hash = %s
           AND revoked_at IS NULL
           AND absolute_expires_at > %s
        RETURNING id
        """,
        (new_token_hash, new_csrf_token, now, old_token_hash, now),
    ).fetchone()
    if row is None:
        return None
    rotated = _fetch_session(connection, int(row["id"]))
    if rotated is None:  # pragma: no cover - defensive
        raise RuntimeError("Session rotated but not found.")
    return rotated


def rotate_session(
    old_token_hash: str,
    new_token_hash: str,
    new_csrf_token: str,
    database: DatabaseResource,
    *,
    now: datetime,
) -> Session | None:
    """Rotate a session in its own transaction and return the stored row.

    Public T10 wrapper over ``rotate_session_in_transaction``: exactly one
    commit (or a full rollback) for the token invalidation and the new token.
    """
    with transaction_scope(database) as connection:
        return rotate_session_in_transaction(
            connection,
            old_token_hash,
            new_token_hash,
            new_csrf_token,
            now=now,
        )


def revoke_session(
    session_id: int, revoked_at: datetime, database: DatabaseResource
) -> bool:
    """Revoke exactly one not yet revoked session (T10).

    Only the row with ``id = session_id`` and ``revoked_at IS NULL`` is
    updated, so revoking one session never affects another session of the same
    account (RF-4, CL-12). A second call is idempotent: it returns ``False``
    and preserves the original ``revoked_at`` instant.
    """
    with transaction_scope(database) as connection:
        cursor = _run(
            connection,
            """
            UPDATE sessions
               SET revoked_at = %s
             WHERE id = %s
               AND revoked_at IS NULL
            """,
            (revoked_at, session_id),
        )
        return cursor.rowcount == 1


def revoke_account_sessions(
    account_id: int, revoked_at: datetime, database: DatabaseResource
) -> int:
    """Revoke every not yet revoked session of ``account_id`` (T10).

    Only rows with ``revoked_at IS NULL`` are touched, so other accounts and
    already-revoked sessions are left intact and an earlier revocation instant
    is never rewritten. Returns the number of rows actually updated.
    """
    with transaction_scope(database) as connection:
        cursor = _run(
            connection,
            """
            UPDATE sessions
               SET revoked_at = %s
             WHERE account_id = %s
               AND revoked_at IS NULL
            """,
            (revoked_at, account_id),
        )
        return int(cursor.rowcount)


def delete_expired_sessions(
    cutoff: datetime, database: DatabaseResource
) -> int:
    """Delete sessions that expired or were revoked strictly before ``cutoff``.

    Removes rows whose ``absolute_expires_at < cutoff`` **or** whose
    ``revoked_at IS NOT NULL AND revoked_at < cutoff``. Active sessions,
    sessions at the exact cutoff instant (``<``, not ``<=``) and recently
    expired/revoked sessions are kept. Returns the number of deleted rows.
    """
    with transaction_scope(database) as connection:
        cursor = _run(
            connection,
            """
            DELETE FROM sessions
             WHERE absolute_expires_at < %s
                OR (revoked_at IS NOT NULL AND revoked_at < %s)
            """,
            (cutoff, cutoff),
        )
        return int(cursor.rowcount)


def count_expired_sessions(
    cutoff: datetime, database: DatabaseResource
) -> int:
    """Count sessions that ``delete_expired_sessions`` would remove (T21).

    Read-only: it uses the exact same predicate as the delete helper, so the
    maintenance ``--dry-run`` reports the real number without touching any row
    and the one-day rule is never duplicated in the script.
    """
    with _scope(database, write=False) as connection:
        row = _run(
            connection,
            """
            SELECT count(*) AS total
              FROM sessions
             WHERE absolute_expires_at < %s
                OR (revoked_at IS NOT NULL AND revoked_at < %s)
            """,
            (cutoff, cutoff),
        ).fetchone()
    return int(row["total"])


def insert_login_attempt_in_transaction(
    connection: Any,
    username: str,
    account_id: int | None,
    success: bool,
    *,
    attempted_at: datetime,
) -> int:
    """Insert one login attempt on an existing connection/transaction (T14).

    ``username`` is normalized before the insert and ``account_id`` stays
    ``NULL`` when the account is unknown, so an attempt never invents a foreign
    key. ``attempted_at`` is supplied by the caller's injected clock; the
    repository does not compute the window. The caller owns the transaction, so
    the attempt is committed or rolled back together with the session and the
    audit row (RF-22, plan §6.1). Blocked attempts are **not** inserted by the
    service (plan §6.2); this helper only records the attempts that actually
    reached password verification.
    """
    normalized = normalize_username(username)
    row = _run(
        connection,
        """
        INSERT INTO login_attempts (
            username, account_id, attempted_at, success
        ) VALUES (%s, %s, %s, %s)
        RETURNING id
        """,
        (normalized, account_id, attempted_at, success),
    ).fetchone()
    return int(row["id"])


def insert_login_attempt(
    username: str,
    account_id: int | None,
    success: bool,
    database: DatabaseResource,
    *,
    attempted_at: datetime,
) -> int:
    """Insert one login attempt in its own transaction and return its id (T14).

    Public wrapper over ``insert_login_attempt_in_transaction``: exactly one
    commit (or a full rollback) and, when the resource is a ``DatabaseTarget``,
    the temporary ``Database`` is closed on every path. The normalization and
    ``account_id`` contract are unchanged.
    """
    with transaction_scope(database) as connection:
        return insert_login_attempt_in_transaction(
            connection,
            username,
            account_id,
            success,
            attempted_at=attempted_at,
        )


def count_failures_in_window(
    username: str,
    database: DatabaseResource,
    *,
    since: datetime,
    until: datetime,
) -> int:
    """Count failed attempts inside ``[since, until]`` after the last success.

    Only rows with ``success = FALSE`` and ``lower(username) = %s`` are counted.
    The window is inclusive on both ends (``>=`` / ``<=``), as fixed by plan
    §6.1. D6 (approved) is implemented here: failures at or before the latest
    ``success = TRUE`` marker of that username do not count, so a successful
    login restarts the failure window. When there is no success marker the
    subquery yields ``-infinity`` and every failure in the window counts. The
    read is performed on the same connection scope as the other repository
    reads and never writes.
    """
    normalized = normalize_username(username)
    with _scope(database, write=False) as connection:
        row = _run(
            connection,
            """
            SELECT count(*) AS total
              FROM login_attempts
             WHERE lower(username) = %s
               AND success = FALSE
               AND attempted_at >= %s
               AND attempted_at <= %s
               AND attempted_at > COALESCE(
                   (
                       SELECT max(attempted_at)
                         FROM login_attempts
                        WHERE lower(username) = %s
                          AND success = TRUE
                   ),
                   '-infinity'::timestamptz
               )
            """,
            (normalized, since, until, normalized),
        ).fetchone()
    return int(row["total"])


def count_login_attempts_before(
    cutoff: datetime, database: DatabaseResource
) -> int:
    """Count login attempts strictly older than ``cutoff`` (T21).

    Read-only companion of ``delete_login_attempts_before``; it shares the exact
    ``attempted_at < cutoff`` predicate so the maintenance ``--dry-run`` reports
    the real number without deleting anything.
    """
    with _scope(database, write=False) as connection:
        row = _run(
            connection,
            "SELECT count(*) AS total FROM login_attempts WHERE attempted_at < %s",
            (cutoff,),
        ).fetchone()
    return int(row["total"])


def delete_login_attempts_before(
    cutoff: datetime, database: DatabaseResource
) -> int:
    """Delete login attempts strictly older than ``cutoff`` and return the count.

    Only ``login_attempts`` is touched: accounts, sessions and audit rows keep
    their data. The comparison is strict (``<``), so a row exactly at the cutoff
    instant is retained. The 30-day policy belongs to
    ``login_service.purge_older_than`` (plan §11, RNF-8).
    """
    with transaction_scope(database) as connection:
        cursor = _run(
            connection,
            "DELETE FROM login_attempts WHERE attempted_at < %s",
            (cutoff,),
        )
        return int(cursor.rowcount)


def insert_account_in_transaction(
    connection: Any,
    username: str,
    role: str,
    password_hash: str,
    *,
    must_change_password: bool = True,
) -> Account:
    """Insert an account on an existing connection/transaction.

    ``username`` is normalized before the insert and ``password_changed_at``
    stays ``NULL``. Uniqueness and role-catalogue errors from PostgreSQL are
    **not** translated: they propagate unchanged so the caller can decide
    whether to map them (T8) or let them surface (T7).
    """
    normalized = normalize_username(username)
    row = _run(
        connection,
        """
        INSERT INTO users (
            username, role, password_hash, must_change_password
        ) VALUES (%s, %s, %s, %s)
        RETURNING id
        """,
        (normalized, role, password_hash, must_change_password),
    ).fetchone()
    created = _fetch_account(connection, int(row["id"]))
    if created is None:  # pragma: no cover - defensive
        raise RuntimeError("Account inserted but not found.")
    return created


def insert_account(
    username: str,
    role: str,
    password_hash: str,
    database: DatabaseResource,
    *,
    must_change_password: bool = True,
) -> Account:
    """Insert an account and return it with its generated id and timestamps.

    Thin T7 wrapper over ``insert_account_in_transaction``: it owns the
    transaction so the observable contract (normalized username, ``NULL``
    ``password_changed_at``, untranslated PostgreSQL errors) is unchanged.
    """
    with transaction_scope(database) as connection:
        return insert_account_in_transaction(
            connection,
            username,
            role,
            password_hash,
            must_change_password=must_change_password,
        )


def update_password_in_transaction(
    connection: Any,
    account_id: int,
    password_hash: str,
    *,
    must_change_password: bool,
    password_changed_at: datetime | None,
) -> Account | None:
    """Replace the password state on an existing connection/transaction.

    Returns the updated account, or ``None`` when the id does not exist. A
    ``rowcount`` of zero returns ``None`` **without** rolling back explicitly:
    the surrounding ``transaction_scope`` decides the transaction outcome.
    """
    cursor = _run(
        connection,
        """
        UPDATE users
           SET password_hash = %s,
               must_change_password = %s,
               password_changed_at = %s,
               updated_at = now()
         WHERE id = %s
        """,
        (
            password_hash,
            must_change_password,
            password_changed_at,
            account_id,
        ),
    )
    if cursor.rowcount == 0:
        return None
    return _fetch_account(connection, account_id)


def update_password(
    account_id: int,
    password_hash: str,
    database: DatabaseResource,
    *,
    must_change_password: bool,
    password_changed_at: datetime | None,
) -> Account | None:
    """Replace the password state of an account in a single ``UPDATE``.

    Returns the updated account, or ``None`` when the id does not exist. The
    manual reset (T8) passes ``must_change_password=True`` and
    ``password_changed_at=None``; the successful change (T16) uses
    ``mark_password_changed``.
    """
    with transaction_scope(database) as connection:
        return update_password_in_transaction(
            connection,
            account_id,
            password_hash,
            must_change_password=must_change_password,
            password_changed_at=password_changed_at,
        )


def mark_password_changed(
    account_id: int,
    password_hash: str,
    changed_at: datetime,
    database: DatabaseResource,
) -> Account | None:
    """Record a successful password change (T16) in a single operation.

    Sets the new hash, clears ``must_change_password``, stores ``changed_at``
    and refreshes ``updated_at``. Returns the updated account or ``None`` when
    the id does not exist. It delegates to ``update_password`` so the change is
    one effective SQL ``UPDATE`` with no observable intermediate state.
    """
    return update_password(
        account_id,
        password_hash,
        database,
        must_change_password=False,
        password_changed_at=changed_at,
    )


def revoke_all_sessions_in_transaction(
    connection: Any, account_id: int
) -> int:
    """Revoke every active session of ``account_id`` on the given connection.

    Only rows with ``revoked_at IS NULL`` are touched, so revoking is
    idempotent and never rewrites an earlier revocation instant. Returns the
    number of sessions actually revoked (plan D13; T8 manual reset).
    """
    cursor = _run(
        connection,
        """
        UPDATE sessions
           SET revoked_at = now()
         WHERE account_id = %s
           AND revoked_at IS NULL
        """,
        (account_id,),
    )
    return int(cursor.rowcount)


def insert_audit(
    connection: Any,
    *,
    actor_account_id: int | None,
    actor_username: str,
    action: str,
    result: str,
    reason: str | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    occurred_at: datetime | None = None,
) -> int:
    """Insert one audit row on the given connection and return its id.

    ``occurred_at`` is optional: when it is ``None`` PostgreSQL applies the
    column default ``now()`` (existing T8 calls keep working), otherwise the
    caller-supplied UTC instant is stored explicitly (T12). The action/result
    catalogues are enforced by PostgreSQL ``CHECK`` constraints, not here, so an
    unsupported value fails the transaction instead of being silently accepted.
    No password, hash or clinical data is part of this contract.
    """
    row = _run(
        connection,
        """
        INSERT INTO audit_log (
            occurred_at, actor_account_id, actor_username, action, result,
            resource_type, resource_id, reason
        ) VALUES (COALESCE(%s::timestamptz, now()), %s, %s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            occurred_at,
            actor_account_id,
            actor_username,
            action,
            result,
            resource_type,
            resource_id,
            reason,
        ),
    ).fetchone()
    return int(row["id"])


def update_audit_result(
    audit_id: int,
    result: str,
    reason: str | None,
    database: DatabaseResource,
) -> bool:
    """Close an existing audit row with its final ``result`` and ``reason``.

    Used by the Spec 020 reschedule flow to turn the ``pending`` row written
    before the effects into ``success`` or ``partial`` (plan §8.3). The row is
    updated in place, so one operation never leaves two audit rows. Returns
    ``True`` only when exactly one row was updated; an unknown id returns
    ``False`` without writing. The catalogue and the id contract belong to
    ``audit_service.update_result``; this helper only executes the SQL.
    """
    with transaction_scope(database) as connection:
        cursor = _run(
            connection,
            "UPDATE audit_log SET result = %s, reason = %s WHERE id = %s",
            (result, reason, audit_id),
        )
        return cursor.rowcount == 1


def query_audit(
    database: DatabaseResource,
    *,
    occurred_from: datetime | None = None,
    occurred_to: datetime | None = None,
    actor_username: str | None = None,
    action: str | None = None,
    result: str | None = None,
    limit: int = 200,
) -> list[Mapping[str, Any]]:
    """Return audit rows matching the filters, newest first (T12).

    Read-only: it never writes. ``occurred_from``/``occurred_to`` are inclusive
    bounds (``>=`` / ``<=``), ``actor_username`` is compared with the stored
    canonical username, and ``limit`` is applied by the SQL ``LIMIT`` clause.
    Ordering is ``occurred_at DESC, id DESC`` so equal instants stay
    deterministic. Argument validation (limit range, UTC instants, catalogues)
    belongs to ``audit_service``.
    """
    conditions: list[str] = []
    params: list[object] = []
    if occurred_from is not None:
        conditions.append("occurred_at >= %s")
        params.append(occurred_from)
    if occurred_to is not None:
        conditions.append("occurred_at <= %s")
        params.append(occurred_to)
    if actor_username is not None:
        conditions.append("actor_username = %s")
        params.append(actor_username)
    if action is not None:
        conditions.append("action = %s")
        params.append(action)
    if result is not None:
        conditions.append("result = %s")
        params.append(result)

    where = ""
    if conditions:
        where = " WHERE " + " AND ".join(conditions)

    query = (
        f"SELECT {_AUDIT_COLUMNS} FROM audit_log{where} "
        "ORDER BY occurred_at DESC, id DESC LIMIT %s"
    )
    params.append(limit)

    with _scope(database, write=False) as connection:
        rows = _run(connection, query, tuple(params)).fetchall()
    return list(rows)


def delete_audit_before(cutoff: datetime, database: DatabaseResource) -> int:
    """Delete audit rows strictly older than ``cutoff`` and return the count.

    Only ``audit_log`` is touched: accounts, sessions and login attempts keep
    their rows. The comparison is strict (``<``), so a row exactly at the cutoff
    instant is retained. Retention policy and cutoff computation belong to
    ``audit_service.purge_older_than`` (RNF-8, T12).
    """
    with transaction_scope(database) as connection:
        cursor = _run(
            connection,
            "DELETE FROM audit_log WHERE occurred_at < %s",
            (cutoff,),
        )
        return int(cursor.rowcount)


def count_audit_before(cutoff: datetime, database: DatabaseResource) -> int:
    """Count audit rows strictly older than ``cutoff`` (T21, ``--dry-run``).

    Read-only companion of ``delete_audit_before``; it shares the strict
    ``occurred_at < cutoff`` predicate so the maintenance script can report the
    exact number of rows a real purge would delete without running any DELETE.
    """
    with _scope(database, write=False) as connection:
        row = _run(
            connection,
            "SELECT count(*) AS total FROM audit_log WHERE occurred_at < %s",
            (cutoff,),
        ).fetchone()
    return int(row["total"])


def delete_audit_before_batch(
    cutoff: datetime, batch_size: int, database: DatabaseResource
) -> int:
    """Delete at most ``batch_size`` audit rows older than ``cutoff`` (T21).

    Runs one short transaction per call so a large retention purge does not hold
    a single long ``DELETE`` over the whole table. The oldest rows are selected
    with ``ORDER BY occurred_at, id LIMIT batch_size`` and then deleted; the
    strict ``occurred_at < cutoff`` boundary is preserved. Returns the number of
    rows removed by this batch. The caller loops until ``rowcount < batch_size``.
    """
    with transaction_scope(database) as connection:
        cursor = _run(
            connection,
            """
            DELETE FROM audit_log
             WHERE id IN (
                 SELECT id
                   FROM audit_log
                  WHERE occurred_at < %s
                  ORDER BY occurred_at, id
                  LIMIT %s
             )
            """,
            (cutoff, batch_size),
        )
        return int(cursor.rowcount)
