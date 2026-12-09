"""Login, lockout window and session creation for Spec 020 (T14).

The service has no Flask, HTTP, template or route concern: it receives the
credentials, the signed login CSRF pair, the session lifetime and the injected
UTC clock, and returns an immutable ``LoginResult``. The web layer (T15) maps the
stable outcome codes to the contractual messages and HTTP status codes.

Flow (plan §6.1):

1. The signed double-submit login CSRF token is validated **first**. When it is
   invalid, credentials are never checked and no session or attempt row is
   created; a non-empty normalized identifier is audited as
   ``login/denied`` with ``reason='csrf_invalid'`` and no invented actor.
2. The identifier is normalized with ``normalize_username`` (trim + lower).
3. The failure window is evaluated **before** verifying the password. Only
   failures inside ``[now - window, now]`` that happened after the latest
   ``login_attempts.success = TRUE`` marker count (D6). At the threshold the
   attempt is audited as ``login/denied`` with ``reason='blocked'`` and returns
   ``BLOCKED`` without inserting a row, verifying the password or creating a
   session.
4. An unknown account is verified against a lazy, precomputed dummy scrypt hash
   of the same cost, so the result is ``INVALID_CREDENTIALS`` just like a wrong
   password.
5. A credential failure inserts ``login_attempts(success=false)`` and audits
   ``login/failure`` with the normalized identifier and no password. Both rows
   are written in **one transaction**; if the audit fails, the attempt is rolled
   back and the exception propagates (RF-22, plan §6.1).
6. A success inserts ``login_attempts(success=true)`` (the D6 restart marker),
   creates the server-side session and audits ``login/success``. The attempt,
   the session and the audit row are written in **one transaction**; if the
   audit fails, both the attempt and the session are rolled back and the
   exception propagates. Only after the commit does the opportunistic
   expired-session cleanup run; its failure is logged as a ``WARNING`` without
   PII and never breaks the login.
7. Failure/success audit writes use ``audit_service.write_in_transaction`` on
   the login transaction (plan §8.2). Any audit write failure (``write`` or
   ``write_in_transaction``) is translated to ``AuditUnavailable`` preserving
   the original exception as ``__cause__``, so T15 can map it to ``503`` while
   the transaction rollback keeps no partial effect; no success is reported
   without its audit row. The blocked and invalid-CSRF denials have no business
   effect and keep using ``audit_service.write`` (their own transaction).

No password, hash, token or CSRF value is stored in ``LoginResult`` or written
to the logs (RNF-7). The dummy hash is computed once, lazily, and never printed.
"""

import logging
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from consultorio.config import Config
from consultorio.errors import AuditUnavailable
from consultorio.persistence.access_repository import (
    Account,
    DatabaseResource,
    count_failures_in_window,
    count_login_attempts_before,
    delete_login_attempts_before,
    get_by_username,
    insert_login_attempt_in_transaction,
    normalize_username,
    transaction_scope,
)
from consultorio.services import (
    access_time,
    audit_service,
    csrf_service,
    session_service,
)
from consultorio.services.audit_service import AuditEntry
from consultorio.services.password_service import hash_password, verify_password
from consultorio.services.session_service import CreatedSession

logger = logging.getLogger(__name__)

# Stable outcome codes consumed by the web layer; never user-facing text.
SUCCESS: str = "success"
INVALID_CREDENTIALS: str = "invalid_credentials"
BLOCKED: str = "blocked"
CSRF_INVALID: str = "csrf_invalid"

#: Login attempts are kept for 30 days (plan §11, RNF-8).
LOGIN_ATTEMPT_RETENTION_DAYS: int = 30

# Lazy cache for the dummy hash used when the account does not exist. It is
# generated with the same scrypt cost as real hashes and never logged.
_DUMMY_HASH: str | None = None


@dataclass(frozen=True)
class LoginResult:
    """Immutable outcome of ``authenticate`` (T15 consumes this contract).

    ``account`` and ``session`` are only present on ``SUCCESS``; every failure
    or block returns both as ``None`` so the result cannot reveal whether the
    identifier exists. The password is not a field and never appears in the
    generated ``repr``; ``Account`` and ``CreatedSession`` already hide the hash,
    the opaque token and the CSRF token from their own representations.
    """

    outcome: str
    account: Account | None = None
    session: CreatedSession | None = None


def _dummy_password_hash() -> str:
    """Return the cached dummy scrypt hash, creating it on first use.

    The random password used to derive it is discarded immediately: only the
    hash is kept so an unknown username still pays the same scrypt cost as a
    real account (plan §6.1, §12). The value is never printed or logged.
    """
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password(secrets.token_urlsafe(32))
    return _DUMMY_HASH


def _login_audit_entry(
    *,
    result: str,
    actor_username: str,
    actor_account_id: int | None,
    reason: str | None,
    occurred_at: datetime,
) -> AuditEntry | None:
    """Build the audit entry for one login outcome, or ``None`` without actor.

    ``actor_username`` is mandatory in the audit contract (RF-16), so an empty
    identifier is never audited and no fictitious actor is invented. The
    password, its hash, the session token and the CSRF value are never part of
    the entry (RNF-7).
    """
    if not actor_username:
        return None
    return AuditEntry(
        action="login",
        result=result,
        actor_username=actor_username,
        actor_account_id=actor_account_id,
        reason=reason,
        occurred_at=occurred_at,
    )


def _write_login_audit(
    *,
    result: str,
    actor_username: str,
    actor_account_id: int | None,
    reason: str | None,
    occurred_at: datetime,
    database: DatabaseResource,
) -> None:
    """Write one ``login`` audit entry in its own transaction.

    Used by the denials that have no business effect (blocked and invalid
    CSRF). Any write failure is translated to ``AuditUnavailable`` (fail-closed
    for a mutable action, RF-22) so T15 maps it to ``503`` instead of an
    unexpected ``500``. The original exception is preserved as ``__cause__``;
    its message, the username and the password are never logged here.
    """
    entry = _login_audit_entry(
        result=result,
        actor_username=actor_username,
        actor_account_id=actor_account_id,
        reason=reason,
        occurred_at=occurred_at,
    )
    if entry is None:
        return
    try:
        audit_service.write(entry, database)
    except Exception as exc:  # noqa: BLE001 - translate audit outage
        raise AuditUnavailable("La auditoría no está disponible.") from exc


def _write_login_audit_in_transaction(
    connection: Any,
    *,
    result: str,
    actor_username: str,
    actor_account_id: int | None,
    reason: str | None,
    occurred_at: datetime,
) -> None:
    """Write one ``login`` audit entry on the caller's transaction.

    The caller owns commit/rollback, so a failing insert aborts the attempt and
    —on success— the session too (RF-22, plan §6.1/§8.2). The failure is
    translated to ``AuditUnavailable`` preserving its cause, so the rollback
    happens and T15 maps it to ``503``. Atomicity and rollback are unchanged.
    """
    entry = _login_audit_entry(
        result=result,
        actor_username=actor_username,
        actor_account_id=actor_account_id,
        reason=reason,
        occurred_at=occurred_at,
    )
    if entry is None:
        return
    try:
        audit_service.write_in_transaction(connection, entry)
    except Exception as exc:  # noqa: BLE001 - translate audit outage
        raise AuditUnavailable("La auditoría no está disponible.") from exc


def _cleanup_expired_sessions(
    database: DatabaseResource, instant: datetime
) -> None:
    """Run the opportunistic session cleanup without ever breaking the login.

    The cleanup is a maintenance nicety (plan §4.4, TC-020-035): if it fails,
    the successful login stays successful. Only the exception class is logged,
    so no username, password, token or database value can leak (RNF-7).
    """
    try:
        session_service.delete_expired(database, now=instant)
    except Exception as exc:  # noqa: BLE001 - opportunistic cleanup must not fail
        logger.warning(
            "Limpieza oportunista de sesiones falló (error=%s).",
            type(exc).__name__,
        )


def authenticate(
    username: str,
    password: str,
    database: DatabaseResource,
    *,
    csrf_token: str | None,
    csrf_cookie: str | None,
    csrf_secret: str,
    absolute_seconds: int,
    max_attempts: int | None = None,
    window_seconds: int | None = None,
    now: datetime | None = None,
) -> LoginResult:
    """Authenticate ``username``/``password`` and return a stable result.

    ``max_attempts`` and ``window_seconds`` default to the validated
    ``Config.LOGIN_MAX_ATTEMPTS`` and ``Config.LOGIN_WINDOW_SECONDS`` values;
    the web layer may pass ``current_app.config`` explicitly. ``now`` defaults
    to ``access_time.now_utc()`` and is used for the window, the attempt rows,
    the session timestamps and the audit instant.

    The function never raises for wrong credentials, an unknown account or an
    active block: it returns ``INVALID_CREDENTIALS`` or ``BLOCKED``. It does
    raise ``AuditUnavailable`` when its audit write fails (RF-22), leaving the
    attempt/session rolled back, and propagates invalid CSRF configuration
    (blank secret) from ``csrf_service``. An empty identifier is treated as
    invalid credentials before any lookup, attempt or audit, because RF-16
    forbids an audit row without an identifiable actor.
    """
    instant = access_time.now_utc() if now is None else now

    # 1. CSRF first: an invalid token never reaches credential verification.
    if not csrf_service.validate_login_token(
        csrf_token, csrf_cookie, csrf_secret
    ):
        normalized = normalize_username(
            username if isinstance(username, str) else ""
        )
        if normalized:
            _write_login_audit(
                result="denied",
                actor_username=normalized,
                actor_account_id=None,
                reason="csrf_invalid",
                occurred_at=instant,
                database=database,
            )
        return LoginResult(outcome=CSRF_INVALID)

    # 2. Normalize the identifier.
    normalized = normalize_username(
        username if isinstance(username, str) else ""
    )
    if not normalized:
        return LoginResult(outcome=INVALID_CREDENTIALS)

    raw_password = password if isinstance(password, str) else ""
    attempts_limit = (
        Config.LOGIN_MAX_ATTEMPTS if max_attempts is None else max_attempts
    )
    window = (
        Config.LOGIN_WINDOW_SECONDS
        if window_seconds is None
        else window_seconds
    )

    # 3. Block before verifying the password. A blocked attempt inserts no row,
    # so it neither extends nor restarts the window (D5, TC-020-017).
    since = instant - timedelta(seconds=window)
    failures = count_failures_in_window(
        normalized, database, since=since, until=instant
    )
    if failures >= attempts_limit:
        _write_login_audit(
            result="denied",
            actor_username=normalized,
            actor_account_id=None,
            reason="blocked",
            occurred_at=instant,
            database=database,
        )
        return LoginResult(outcome=BLOCKED)

    # 4. Look up the account and verify the password (or a same-cost dummy).
    account = get_by_username(normalized, database)
    if account is None:
        password_ok = verify_password(raw_password, _dummy_password_hash())
    else:
        password_ok = verify_password(raw_password, account.password_hash)

    # 5. Credential failure: record the attempt and audit without the password.
    # The attempt and its audit row share one transaction, so a failing audit
    # rolls the attempt back and the exception propagates (RF-22).
    if account is None or not password_ok:
        actor_account_id = account.id if account is not None else None
        with transaction_scope(database) as connection:
            insert_login_attempt_in_transaction(
                connection,
                normalized,
                actor_account_id,
                False,
                attempted_at=instant,
            )
            _write_login_audit_in_transaction(
                connection,
                result="failure",
                actor_username=normalized,
                actor_account_id=actor_account_id,
                reason="invalid_credentials",
                occurred_at=instant,
            )
        return LoginResult(outcome=INVALID_CREDENTIALS)

    # 6. Success: the success row is the D6 restart marker, the session and the
    # audit row are written in the same transaction. A failing audit rolls back
    # the attempt and the session, so no partial login survives (RF-22).
    with transaction_scope(database) as connection:
        insert_login_attempt_in_transaction(
            connection,
            normalized,
            account.id,
            True,
            attempted_at=instant,
        )
        created = session_service.create_in_transaction(
            connection,
            account,
            absolute_seconds=absolute_seconds,
            now=instant,
        )
        _write_login_audit_in_transaction(
            connection,
            result="success",
            actor_username=account.username,
            actor_account_id=account.id,
            reason=None,
            occurred_at=instant,
        )

    # 7. Opportunistic cleanup after the commit; never breaks the login and
    # never runs inside the login transaction.
    _cleanup_expired_sessions(database, instant)

    return LoginResult(outcome=SUCCESS, account=account, session=created)


def _normalize_now(value: datetime) -> datetime:
    """Return ``value`` as an aware UTC instant; reject naive datetimes.

    The maintenance routine must never mix time zones (RNF-9). The message never
    echoes the value.
    """
    if not isinstance(value, datetime):
        raise ValueError("El instante debe ser un datetime.")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("El instante debe incluir zona horaria (aware).")
    return value.astimezone(UTC)


def purge_older_than(
    database: DatabaseResource,
    *,
    retention_days: int = LOGIN_ATTEMPT_RETENTION_DAYS,
    now: datetime | None = None,
    dry_run: bool = False,
) -> int:
    """Delete login attempts older than ``retention_days`` and return the count.

    T21 retention routine (plan §11): ``login_attempts`` is kept for 30 days.
    The cutoff is ``now - retention_days`` (default ``access_time.now_utc()``)
    and the comparison is strict, so a row exactly at the cutoff is retained.
    Only ``login_attempts`` is affected: accounts, sessions and ``audit_log``
    are untouched. ``retention_days`` must be an integer ``>= 1`` and a naive
    ``now`` is rejected.

    ``dry_run=True`` returns how many rows a real purge would delete without
    executing any DELETE. No password, hash or username is ever logged.
    """
    if (
        isinstance(retention_days, bool)
        or not isinstance(retention_days, int)
        or retention_days < 1
    ):
        raise ValueError("retention_days debe ser un entero mayor o igual a 1.")

    instant = access_time.now_utc() if now is None else _normalize_now(now)
    cutoff = instant - timedelta(days=retention_days)
    if dry_run:
        return count_login_attempts_before(cutoff, database)
    return delete_login_attempts_before(cutoff, database)
