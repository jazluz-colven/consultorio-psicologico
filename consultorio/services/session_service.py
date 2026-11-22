"""Server-side session lifecycle for Spec 020 (T9: create and validate).

Sessions are opaque and live in PostgreSQL: the browser receives a random token
and the database stores only its SHA-256 hash, so reading ``sessions`` cannot
reconstruct the cookie (RF-4, RNF-4, RNF-7). Validation enforces the idle
window and the absolute lifetime from the values stored at creation, using the
injectable UTC clock (``access_time``); an accepted request performs exactly one
write (``touch`` of ``last_seen_at``).

This module resolves **only** session + account. Roles, ``must_change_password``
and every HTTP/Flask concern stay in the caller (T13): the returned
``SessionContext`` carries the ``Account`` so the guard can decide. Rotation,
revocation and cleanup belong to T10 and are not implemented here.

No token, hash, CSRF token or personal data is ever logged, and the clear token
appears only in ``CreatedSession.token`` with ``repr=False``.
"""

import hashlib
import secrets
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta

from consultorio.persistence.access_repository import (
    Account,
    DatabaseResource,
    Session,
    find_by_token_hash,
    get_by_id,
    insert_session,
    touch,
)
from consultorio.services import access_time

SESSION_COOKIE_NAME: str = "consultorio_session"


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
    ``CreatedSession`` (RNF-7).
    """
    instant = access_time.now_utc() if now is None else now
    token = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(32)
    session = insert_session(
        hash_token(token),
        account.id,
        csrf_token,
        database,
        created_at=instant,
        last_seen_at=instant,
        absolute_expires_at=instant + timedelta(seconds=absolute_seconds),
    )
    return CreatedSession(token=token, session=session)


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
