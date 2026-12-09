"""Server-side session lifecycle for Spec 020 (T9/T10).

Sessions are opaque and live in PostgreSQL: the browser receives a random token
and the database stores only its SHA-256 hash, so reading ``sessions`` cannot
reconstruct the cookie (RF-4, RNF-4, RNF-7). Validation enforces the idle
window and the absolute lifetime from the values stored at creation, using the
injectable UTC clock (``access_time``); an accepted request performs exactly one
write (``touch`` of ``last_seen_at``).

This module resolves **only** session + account. Roles, ``must_change_password``
and every HTTP/Flask concern stay in the caller (T13): the returned
``SessionContext`` carries the ``Account`` so the guard can decide. T9 covers
creation and validation; T10 adds rotation (``rotate``), revocation
(``revoke``/``revoke_all_for_account``) and cleanup (``delete_expired``), all
driven by the same injectable clock.

No token, hash, CSRF token or personal data is ever logged, and the clear token
appears only in ``CreatedSession.token`` with ``repr=False``.
"""

import hashlib
import secrets
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any

from consultorio.persistence.access_repository import (
    Account,
    DatabaseResource,
    Session,
    count_expired_sessions,
    delete_expired_sessions,
    find_by_token_hash,
    get_by_id,
    insert_session_in_transaction,
    revoke_account_sessions,
    revoke_session,
    rotate_session_in_transaction,
    touch,
    transaction_scope,
)
from consultorio.services import access_time

SESSION_COOKIE_NAME: str = "consultorio_session"

#: Expired/revoked sessions are removed one day after expiry/revocation
#: (plan §11). The maintenance script reuses this value for its report, never
#: by re-implementing the deletion predicate.
SESSION_CLEANUP_RETENTION_DAYS: int = 1


@dataclass(frozen=True)
class CreatedSession:
    """A freshly created session plus its clear token (excluded from ``repr``).

    ``token`` is returned to the web layer once so it can be placed in the
    cookie; it is never persisted and never represented in logs (RNF-7).
    """

    token: str = field(repr=False)
    session: Session


@dataclass(frozen=True)
class SessionContext:
    """A validated session together with its account.

    The guard reads the role and ``must_change_password`` from ``account``;
    the session keeps the CSRF token for the web layer (both excluded from the
    generated ``repr`` through their own dataclasses).
    """

    session: Session
    account: Account


def hash_token(token: str) -> str:
    """Return the SHA-256 hex digest stored in ``sessions.token_hash``.

    The opaque token is never written to the database; only this 64-character
    digest is (RF-4, plan §2.1).
    """
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_in_transaction(
    connection: Any,
    account: Account,
    *,
    absolute_seconds: int,
    now: datetime | None = None,
) -> CreatedSession:
    """Create a session on an existing connection/transaction and return it.

    Same token generation and stored values as ``create`` (RNF-4, RNF-7), but
    the ``INSERT`` runs on the caller's connection and the caller owns the
    commit/rollback. Login uses this so the session is committed or discarded
    together with the attempt and its audit row (RF-22, plan §6.1).
    """
    instant = access_time.now_utc() if now is None else now
    token = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(32)
    session = insert_session_in_transaction(
        connection,
        hash_token(token),
        account.id,
        csrf_token,
        created_at=instant,
        last_seen_at=instant,
        absolute_expires_at=instant + timedelta(seconds=absolute_seconds),
    )
    return CreatedSession(token=token, session=session)


def create(
    account: Account,
    database: DatabaseResource,
    *,
    absolute_seconds: int,
    now: datetime | None = None,
) -> CreatedSession:
    """Create a session for ``account`` and return its clear token.

    Generates 32 random URL-safe bytes for the token and for the session CSRF
    token (RNF-4), stores only ``sha256(token)`` and fixes ``created_at``,
    ``last_seen_at`` and ``absolute_expires_at`` from ``now`` (default
    ``access_time.now_utc()``). The token reaches the caller only through
    ``CreatedSession`` (RNF-7). The insert is delegated to
    ``create_in_transaction`` inside its own ``transaction_scope``, so the
    public contract is unchanged: exactly one commit (or a full rollback).
    """
    with transaction_scope(database) as connection:
        return create_in_transaction(
            connection,
            account,
            absolute_seconds=absolute_seconds,
            now=now,
        )


def validate(
    token: str | None,
    database: DatabaseResource,
    *,
    idle_seconds: int,
    now: datetime | None = None,
) -> SessionContext | None:
    """Resolve ``token`` to a valid session and account, or ``None``.

    Returns ``None`` without writing when the token is missing/empty, unknown,
    revoked, past its server-side absolute expiry (``now >=
    absolute_expires_at``) or idle for longer than ``idle_seconds`` (strictly
    greater, so exactly 30 minutes still validates; RF-5, TC-020-009/010/011).
    It also returns ``None`` when the account row is gone or when the final
    ``touch`` updates no row.

    A successful validation loads the account (role and
    ``must_change_password`` are left to the caller) and performs one write:
    ``last_seen_at = now``. The returned session reflects that new instant.

    The absolute lifetime is not a parameter: it is the
    ``absolute_expires_at`` stored at creation time (``create``), so this
    function cannot be told a different lifetime than the one persisted.
    """
    if not token:
        return None

    instant = access_time.now_utc() if now is None else now
    session = find_by_token_hash(hash_token(token), database)
    if session is None:
        return None
    if session.revoked_at is not None:
        return None
    if instant >= session.absolute_expires_at:
        return None
    if instant - session.last_seen_at > timedelta(seconds=idle_seconds):
        return None

    account = get_by_id(session.account_id, database)
    if account is None:
        return None
    if not touch(session.id, instant, database):
        return None

    return SessionContext(
        session=replace(session, last_seen_at=instant),
        account=account,
    )


def rotate_in_transaction(
    connection: Any,
    old_token_hash: str,
    *,
    now: datetime | None = None,
) -> CreatedSession | None:
    """Rotate a live session on the caller's connection/transaction (T16).

    Same token generation and stored values as ``rotate``, but the
    ``UPDATE ... RETURNING`` runs on the caller's connection and the caller owns
    the commit/rollback. The forced password change uses this so the new
    password, ``must_change_password=FALSE``, the rotated token and the audit
    row are committed or discarded together (RF-22, plan §3.3).

    ``old_token_hash`` is the stored SHA-256 digest of the current session, not
    the clear cookie value, so the service never needs the opaque token. The
    rotation only succeeds for a session that is neither revoked nor absolutely
    expired at ``now`` (``absolute_expires_at > now``); ``id``, ``account_id``,
    ``created_at`` and ``absolute_expires_at`` are preserved while
    ``last_seen_at`` becomes ``now``. Returns ``None`` without any effect when
    the hash is empty, unknown, revoked or absolutely expired. The clear new
    token is exposed only through ``CreatedSession.token`` (``repr=False``).
    """
    if not old_token_hash:
        return None

    instant = access_time.now_utc() if now is None else now
    new_token = secrets.token_urlsafe(32)
    new_csrf_token = secrets.token_urlsafe(32)
    session = rotate_session_in_transaction(
        connection,
        old_token_hash,
        hash_token(new_token),
        new_csrf_token,
        now=instant,
    )
    if session is None:
        return None

    return CreatedSession(token=new_token, session=session)


def rotate(
    token: str | None,
    database: DatabaseResource,
    *,
    now: datetime | None = None,
) -> CreatedSession | None:
    """Rotate a live session to a new token and CSRF token (T10).

    Generates a fresh opaque token and CSRF token (``secrets.token_urlsafe(32)``
    each) and replaces the old token hash in a single atomic
    ``UPDATE ... RETURNING``. The rotation only succeeds for a session that is
    neither revoked nor absolutely expired at ``now`` (``absolute_expires_at >
    now``); ``id``, ``account_id``, ``created_at`` and ``absolute_expires_at``
    are preserved while ``last_seen_at`` becomes ``now``.

    Precondition: the caller must have validated the session beforehand,
    including the idle window. ``rotate`` does **not** re-check
    ``idle_seconds``; it is meant to run right after the guard (T16), which
    already rejected idle sessions. Passing a stale token here only re-applies
    the revoked/absolute-expiry conditions, not the idle one.

    Returns ``None`` without any effect when the token is ``None``/empty,
    unknown, revoked or absolutely expired. The clear new token is exposed only
    through ``CreatedSession.token`` (``repr=False``); the old token stops
    validating and the new one validates (TC-020-012).

    This public wrapper owns the transaction and delegates the write to
    ``rotate_in_transaction`` so the observable contract is unchanged.
    """
    if not token:
        return None

    with transaction_scope(database) as connection:
        return rotate_in_transaction(
            connection, hash_token(token), now=now
        )


def revoke(
    session_id: int,
    database: DatabaseResource,
    *,
    now: datetime | None = None,
) -> bool:
    """Revoke exactly one session, leaving the others untouched (T10).

    Sets ``revoked_at = now`` only for the given session and only while it has
    not yet been revoked, so closing one browser never affects another
    simultaneous session of the same account (RF-4, CL-12). Returns ``True``
    when one row changed; an unknown or already-revoked session returns
    ``False`` without effect and keeps its original ``revoked_at``.
    """
    instant = access_time.now_utc() if now is None else now
    return revoke_session(session_id, instant, database)


def revoke_all_for_account(
    account_id: int,
    database: DatabaseResource,
    *,
    now: datetime | None = None,
) -> int:
    """Revoke every not yet revoked session of ``account_id`` (T10).

    Used by the manual reset and the forced password change (plan §4.3). Other
    accounts and already-revoked sessions are untouched, and the original
    revocation instant of a revoked session is preserved. Returns the number of
    sessions actually revoked.
    """
    instant = access_time.now_utc() if now is None else now
    return revoke_account_sessions(account_id, instant, database)


def delete_expired(
    database: DatabaseResource,
    *,
    now: datetime | None = None,
    dry_run: bool = False,
) -> int:
    """Delete sessions expired or revoked more than one day ago (T10/T21).

    Removes rows with ``absolute_expires_at < now - 1 day`` or with
    ``revoked_at IS NOT NULL AND revoked_at < now - 1 day``. Active sessions,
    non-expired sessions and rows at the exact cutoff instant (``<``, not
    ``<=``) are kept. Returns the number of deleted rows. The opportunistic
    invocation after a successful login belongs to T14; this function only
    implements and tests the cleanup itself (TC-020-035).

    ``dry_run=True`` (T21 maintenance) returns the number of rows that would be
    removed **without deleting anything**; it reuses the same one-day rule (the
    script never duplicates it).
    """
    instant = access_time.now_utc() if now is None else now
    cutoff = instant - timedelta(days=SESSION_CLEANUP_RETENTION_DAYS)
    if dry_run:
        return count_expired_sessions(cutoff, database)
    return delete_expired_sessions(cutoff, database)
