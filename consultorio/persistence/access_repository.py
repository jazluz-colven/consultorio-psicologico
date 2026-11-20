"""Data access for internal accounts (Spec 020, T7); no business rules.

This module owns **only the accounts slice** of ``users``. Sessions, login
attempts and audit rows belong to T9/T12/T14 and are not implemented here.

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


def insert_account(
    username: str,
    role: str,
    password_hash: str,
    database: DatabaseResource,
    *,
    must_change_password: bool = True,
) -> Account:
    """Insert an account and return it with its generated id and timestamps.

    ``username`` is normalized before the insert; ``password_changed_at`` stays
    ``NULL``. Uniqueness and role-catalogue errors from PostgreSQL are **not**
    translated: they propagate unchanged to the caller.
    """
    normalized = normalize_username(username)
    with _scope(database, write=True) as connection:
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
        account_id = int(row["id"])
        created = _fetch_account(connection, account_id)
    if created is None:  # pragma: no cover - defensive
        raise RuntimeError("Account inserted but not found.")
    return created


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
    with _scope(database, write=True) as connection:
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
            connection.rollback()
            return None
        updated = _fetch_account(connection, account_id)
    return updated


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
