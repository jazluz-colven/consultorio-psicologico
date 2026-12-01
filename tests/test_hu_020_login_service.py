"""Login service tests for Spec 020 (T14).

Everything runs against a real PostgreSQL schema provided by ``pg_target``
(``TEST_DATABASE_URL`` is mandatory; no ``skip``/``xfail`` and no database
mocks). The clock is frozen with ``access_time.freeze()`` so the lockout window
and the audit instants are deterministic. ``monkeypatch`` is used only to prove
that a blocked login does not verify the password, that an invalid CSRF does not
verify credentials, and to force the opportunistic cleanup or the audit insert
to fail; it never replaces the database.

Covers TC-020-013 (correct credentials create a session and audit success),
TC-020-014 (unknown user and wrong password are indistinguishable),
TC-020-015 (five failures block even with the right password), TC-020-016
(lockout expires just after the window), TC-020-017 (blocked attempts insert no
row and do not extend the window), TC-020-018 (success resets the failure
count, D6), the service part of TC-020-021 (invalid CSRF), TC-020-030 (a login
audit failure in both the success and the failure path leaves no session, no
attempt and no audit row) and TC-020-035 (opportunistic cleanup after a
successful login). Also covers RF-1, RF-2, RF-3, RF-6, RF-22 (login part),
RNF-6, CL-7, CL-11 (login part) and RNF-7.
"""

import logging
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta

import pytest

from consultorio.errors import AuditUnavailable
from consultorio.persistence import access_repository as repository
from consultorio.persistence.database import Database, DatabaseTarget
from consultorio.services import (
    access_time,
    csrf_service,
    login_service,
    password_service,
    session_service,
)
from consultorio.services.login_service import (
    BLOCKED,
    CSRF_INVALID,
    INVALID_CREDENTIALS,
    SUCCESS,
    LoginResult,
)

FIXED = datetime(2026, 11, 18, 10, 0, 0, tzinfo=UTC)
USERNAME = "psicologa"
PASSWORD = "ClaveSegura-2026"
WRONG_PASSWORD = "ClaveIncorrecta-2026"
SECRET = "test-login-csrf-secret-not-for-production"
ABSOLUTE_SECONDS = 28800
MAX_ATTEMPTS = 5
WINDOW_SECONDS = 900


@pytest.fixture()
def pg_database(pg_target: DatabaseTarget) -> Database:
    database = Database(pg_target)
    database.ensure_schema()
    return database


def _create_account(
    database: Database,
    username: str = USERNAME,
    role: str = "psychologist",
    *,
    password: str = PASSWORD,
    must_change_password: bool = False,
):
    return repository.insert_account(
        username,
        role,
        password_service.hash_password(password),
        database,
        must_change_password=must_change_password,
    )


def _csrf() -> tuple[str, str]:
    token = csrf_service.new_login_token(SECRET)
    return token.token, token.nonce


def _authenticate(
    database: Database,
    *,
    username: str = USERNAME,
    password: str = PASSWORD,
    at: datetime = FIXED,
    csrf_token: str | None = None,
    csrf_cookie: str | None = None,
    absolute_seconds: int = ABSOLUTE_SECONDS,
    max_attempts: int = MAX_ATTEMPTS,
    window_seconds: int = WINDOW_SECONDS,
) -> LoginResult:
    if csrf_token is None and csrf_cookie is None:
        csrf_token, csrf_cookie = _csrf()
    with access_time.freeze(at):
        return login_service.authenticate(
            username,
            password,
            database,
            csrf_token=csrf_token,
            csrf_cookie=csrf_cookie,
            csrf_secret=SECRET,
            absolute_seconds=absolute_seconds,
            max_attempts=max_attempts,
            window_seconds=window_seconds,
        )


def _count(database: Database, table: str) -> int:
    with database.connection() as connection:
        row = connection.execute(
            f"SELECT count(*) AS total FROM {table}"
        ).fetchone()
    return int(row["total"])


def _attempts(database: Database) -> list[dict]:
    with database.connection() as connection:
        rows = connection.execute(
            """
            SELECT id, username, account_id, attempted_at, success
              FROM login_attempts
             ORDER BY id
            """
        ).fetchall()
    return [dict(row) for row in rows]


def _audit(database: Database) -> list[dict]:
    with database.connection() as connection:
        rows = connection.execute(
            """
            SELECT id, occurred_at, actor_account_id, actor_username, action,
                   result, reason
              FROM audit_log
             ORDER BY id
            """
        ).fetchall()
    return [dict(row) for row in rows]


def _sessions(database: Database) -> list[dict]:
    with database.connection() as connection:
        rows = connection.execute(
            """
            SELECT id, token_hash, account_id, csrf_token, created_at,
                   last_seen_at, absolute_expires_at, revoked_at
              FROM sessions
             ORDER BY id
            """
        ).fetchall()
    return [dict(row) for row in rows]


# ---------------------------------------------------------------------------
# TC-020-013 — correct credentials create a session and audit login/success
# ---------------------------------------------------------------------------


def test_tc_020_013_correct_credentials_create_session_and_audit_success(
    pg_database: Database,
) -> None:
    account = _create_account(pg_database)

    result = _authenticate(pg_database)

    assert isinstance(result, LoginResult)
    assert result.outcome == SUCCESS
    assert result.account is not None
    assert result.account.id == account.id
    assert result.session is not None
    created = result.session

    attempts = _attempts(pg_database)
    assert len(attempts) == 1
    assert attempts[0]["username"] == USERNAME
    assert attempts[0]["account_id"] == account.id
    assert attempts[0]["success"] is True
    assert attempts[0]["attempted_at"] == FIXED

    sessions = _sessions(pg_database)
    assert len(sessions) == 1
    stored = sessions[0]
    assert stored["id"] == created.session.id
    assert stored["account_id"] == account.id
    assert stored["token_hash"] == session_service.hash_token(created.token)
    assert stored["csrf_token"] == created.session.csrf_token
    assert stored["created_at"] == FIXED
    assert stored["last_seen_at"] == FIXED
    assert stored["absolute_expires_at"] == (
        FIXED + timedelta(seconds=ABSOLUTE_SECONDS)
    )
    assert stored["revoked_at"] is None

    audit = _audit(pg_database)
    assert len(audit) == 1
    entry = audit[0]
    assert entry["action"] == "login"
    assert entry["result"] == "success"
    assert entry["reason"] is None
    assert entry["actor_username"] == USERNAME
    assert entry["actor_account_id"] == account.id
    assert entry["occurred_at"] == FIXED

    rendered = (
        repr(result)
        + repr(created)
        + repr(created.session)
        + repr(result.account)
        + str(entry)
    )
    assert PASSWORD not in rendered
    assert account.password_hash not in rendered
    assert created.token not in rendered
    assert created.session.csrf_token not in rendered


# ---------------------------------------------------------------------------
# TC-020-014 — unknown user and wrong password are indistinguishable
# ---------------------------------------------------------------------------


def test_tc_020_014_unknown_user_and_wrong_password_are_indistinguishable(
    pg_database: Database,
) -> None:
    account = _create_account(pg_database)

    wrong = _authenticate(pg_database, password=WRONG_PASSWORD)
    missing = _authenticate(
        pg_database, username="fantasma", password=WRONG_PASSWORD
    )

    assert wrong.outcome == INVALID_CREDENTIALS
    assert missing.outcome == INVALID_CREDENTIALS
    assert wrong.account is None and wrong.session is None
    assert missing.account is None and missing.session is None
    # The service result is stable and carries no hint about the account.
    assert wrong == missing

    assert _count(pg_database, "sessions") == 0
    attempts = _attempts(pg_database)
    assert len(attempts) == 2
    assert attempts[0]["username"] == USERNAME
    assert attempts[0]["account_id"] == account.id
    assert attempts[0]["success"] is False
    assert attempts[1]["username"] == "fantasma"
    assert attempts[1]["account_id"] is None
    assert attempts[1]["success"] is False

    audit = _audit(pg_database)
    assert len(audit) == 2
    for entry in audit:
        assert entry["action"] == "login"
        assert entry["result"] == "failure"
        assert entry["reason"] == "invalid_credentials"
        assert entry["actor_username"] in {USERNAME, "fantasma"}
        assert PASSWORD not in str(entry)
        assert WRONG_PASSWORD not in str(entry)

    by_actor = {entry["actor_username"]: entry for entry in audit}
    assert by_actor[USERNAME]["actor_account_id"] == account.id
    assert by_actor["fantasma"]["actor_account_id"] is None


# ---------------------------------------------------------------------------
# TC-020-015 — five failures block even with the correct password
# ---------------------------------------------------------------------------


def test_tc_020_015_five_failures_block_even_with_correct_password(
    pg_database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    _create_account(pg_database)

    for _ in range(MAX_ATTEMPTS):
        result = _authenticate(pg_database, password=WRONG_PASSWORD)
        assert result.outcome == INVALID_CREDENTIALS

    assert _count(pg_database, "login_attempts") == MAX_ATTEMPTS
    assert _count(pg_database, "sessions") == 0

    def _must_not_verify(*args: object, **kwargs: object) -> bool:
        raise AssertionError(
            "password verification must not run while the account is blocked"
        )

    monkeypatch.setattr(login_service, "verify_password", _must_not_verify)
    blocked = _authenticate(pg_database, password=PASSWORD)

    assert blocked.outcome == BLOCKED
    assert blocked.account is None and blocked.session is None
    assert _count(pg_database, "login_attempts") == MAX_ATTEMPTS
    assert _count(pg_database, "sessions") == 0

    audit = _audit(pg_database)
    failures = [entry for entry in audit if entry["result"] == "failure"]
    denials = [entry for entry in audit if entry["result"] == "denied"]
    assert len(failures) == MAX_ATTEMPTS
    assert len(denials) == 1
    assert denials[0]["action"] == "login"
    assert denials[0]["reason"] == "blocked"
    assert denials[0]["actor_username"] == USERNAME
    # The block is checked before the account lookup: no invented account.
    assert denials[0]["actor_account_id"] is None


# ---------------------------------------------------------------------------
# TC-020-016 — the lockout expires just after the inclusive window
# ---------------------------------------------------------------------------


def test_tc_020_016_lockout_expires_just_after_the_window(
    pg_database: Database,
) -> None:
    _create_account(pg_database)

    for _ in range(MAX_ATTEMPTS):
        assert (
            _authenticate(pg_database, password=WRONG_PASSWORD).outcome
            == INVALID_CREDENTIALS
        )

    # The window is inclusive: at exactly now + window the failures at `now`
    # still count.
    at_boundary = FIXED + timedelta(seconds=WINDOW_SECONDS)
    still_blocked = _authenticate(
        pg_database, password=PASSWORD, at=at_boundary
    )
    assert still_blocked.outcome == BLOCKED
    assert still_blocked.session is None
    assert _count(pg_database, "sessions") == 0
    assert _count(pg_database, "login_attempts") == MAX_ATTEMPTS

    # One second later the old failures are outside [now - window, now].
    after = at_boundary + timedelta(seconds=1)
    allowed = _authenticate(pg_database, password=PASSWORD, at=after)
    assert allowed.outcome == SUCCESS
    assert allowed.session is not None
    assert _count(pg_database, "sessions") == 1
    assert _count(pg_database, "login_attempts") == MAX_ATTEMPTS + 1


# ---------------------------------------------------------------------------
# TC-020-017 — blocked attempts insert no row and do not extend the window
# ---------------------------------------------------------------------------


def test_tc_020_017_blocked_attempts_do_not_insert_rows_or_extend_window(
    pg_database: Database,
) -> None:
    _create_account(pg_database)

    for _ in range(MAX_ATTEMPTS):
        assert (
            _authenticate(pg_database, password=WRONG_PASSWORD).outcome
            == INVALID_CREDENTIALS
        )

    for offset in (100, 200):
        blocked = _authenticate(
            pg_database,
            password=PASSWORD,
            at=FIXED + timedelta(seconds=offset),
        )
        assert blocked.outcome == BLOCKED

    # Blocked attempts never insert a row, so they cannot keep the window alive.
    assert _count(pg_database, "login_attempts") == MAX_ATTEMPTS
    assert _count(pg_database, "sessions") == 0

    after = FIXED + timedelta(seconds=WINDOW_SECONDS + 1)
    allowed = _authenticate(pg_database, password=PASSWORD, at=after)
    assert allowed.outcome == SUCCESS
    assert _count(pg_database, "login_attempts") == MAX_ATTEMPTS + 1


# ---------------------------------------------------------------------------
# TC-020-018 — a successful login resets the failure count (D6)
# ---------------------------------------------------------------------------


def test_tc_020_018_success_resets_the_failure_count(
    pg_database: Database,
) -> None:
    _create_account(pg_database)

    for _ in range(3):
        assert (
            _authenticate(pg_database, password=WRONG_PASSWORD).outcome
            == INVALID_CREDENTIALS
        )

    first_success = _authenticate(
        pg_database, password=PASSWORD, at=FIXED + timedelta(seconds=1)
    )
    assert first_success.outcome == SUCCESS

    # These four failures are the only ones after the success marker.
    for _ in range(4):
        assert (
            _authenticate(
                pg_database,
                password=WRONG_PASSWORD,
                at=FIXED + timedelta(seconds=2),
            ).outcome
            == INVALID_CREDENTIALS
        )

    # If D6 were not implemented, the three failures before the success would
    # add up to seven and this correct password would be blocked.
    second_success = _authenticate(
        pg_database, password=PASSWORD, at=FIXED + timedelta(seconds=3)
    )
    assert second_success.outcome == SUCCESS
    assert second_success.session is not None

    assert _count(pg_database, "sessions") == 2
    assert _count(pg_database, "login_attempts") == 3 + 1 + 4 + 1


# ---------------------------------------------------------------------------
# TC-020-021 (service part) — invalid login CSRF creates nothing
# ---------------------------------------------------------------------------


def test_csrf_invalid_returns_stable_code_without_session_or_attempt(
    pg_database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    _create_account(pg_database)
    token = csrf_service.new_login_token(SECRET)

    def _must_not_verify(*args: object, **kwargs: object) -> bool:
        raise AssertionError(
            "credentials must not be verified when the CSRF token is invalid"
        )

    monkeypatch.setattr(login_service, "verify_password", _must_not_verify)

    result = _authenticate(
        pg_database,
        csrf_token=token.token,
        csrf_cookie="different-nonce",
    )

    assert result.outcome == CSRF_INVALID
    assert result.account is None and result.session is None
    assert _count(pg_database, "sessions") == 0
    assert _count(pg_database, "login_attempts") == 0

    audit = _audit(pg_database)
    assert len(audit) == 1
    entry = audit[0]
    assert entry["action"] == "login"
    assert entry["result"] == "denied"
    assert entry["reason"] == "csrf_invalid"
    assert entry["actor_username"] == USERNAME
    assert entry["actor_account_id"] is None


def test_csrf_invalid_with_empty_username_does_not_invent_an_actor(
    pg_database: Database,
) -> None:
    _create_account(pg_database)
    token = csrf_service.new_login_token(SECRET)

    result = _authenticate(
        pg_database,
        username="   ",
        csrf_token=token.token,
        csrf_cookie="different-nonce",
    )

    assert result.outcome == CSRF_INVALID
    assert _count(pg_database, "sessions") == 0
    assert _count(pg_database, "login_attempts") == 0
    assert _count(pg_database, "audit_log") == 0


# ---------------------------------------------------------------------------
# Identifier normalization and empty identifier with a valid CSRF
# ---------------------------------------------------------------------------


def test_normalizes_identifier_for_lookup_attempt_and_audit(
    pg_database: Database,
) -> None:
    account = _create_account(pg_database)

    result = _authenticate(pg_database, username="  PSICOLOGA  ")

    assert result.outcome == SUCCESS
    assert result.account is not None
    assert result.account.id == account.id

    attempts = _attempts(pg_database)
    assert len(attempts) == 1
    assert attempts[0]["username"] == USERNAME

    audit = _audit(pg_database)
    assert len(audit) == 1
    assert audit[0]["actor_username"] == USERNAME
    assert audit[0]["result"] == "success"


def test_empty_identifier_with_valid_csrf_has_no_side_effects(
    pg_database: Database,
) -> None:
    _create_account(pg_database)

    result = _authenticate(pg_database, username="   ", password=PASSWORD)

    assert result.outcome == INVALID_CREDENTIALS
    assert result.account is None and result.session is None
    assert _count(pg_database, "sessions") == 0
    assert _count(pg_database, "login_attempts") == 0
    assert _count(pg_database, "audit_log") == 0


# ---------------------------------------------------------------------------
# TC-020-035 — opportunistic session cleanup after a successful login
# ---------------------------------------------------------------------------


def test_opportunistic_cleanup_removes_expired_sessions_after_successful_login(
    pg_database: Database,
) -> None:
    account = _create_account(pg_database)
    expired = repository.insert_session(
        "expired-token-hash",
        account.id,
        "expired-csrf",
        pg_database,
        created_at=FIXED - timedelta(days=2),
        last_seen_at=FIXED - timedelta(days=2),
        absolute_expires_at=FIXED - timedelta(days=1, seconds=1),
    )
    active = repository.insert_session(
        "active-token-hash",
        account.id,
        "active-csrf",
        pg_database,
        created_at=FIXED - timedelta(hours=1),
        last_seen_at=FIXED - timedelta(hours=1),
        absolute_expires_at=FIXED + timedelta(hours=1),
    )

    result = _authenticate(pg_database)

    assert result.outcome == SUCCESS
    assert result.session is not None

    ids = {row["id"] for row in _sessions(pg_database)}
    assert expired.id not in ids
    assert active.id in ids
    assert result.session.session.id in ids
    assert len(ids) == 2


def test_cleanup_failure_does_not_break_successful_login(
    pg_database: Database,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _create_account(pg_database)

    def _fail_cleanup(*args: object, **kwargs: object) -> int:
        raise RuntimeError(f"cleanup failed for {USERNAME} {PASSWORD}")

    monkeypatch.setattr(session_service, "delete_expired", _fail_cleanup)
    caplog.set_level(logging.WARNING)

    result = _authenticate(pg_database)

    assert result.outcome == SUCCESS
    assert result.session is not None
    assert _count(pg_database, "sessions") == 1
    assert _count(pg_database, "audit_log") == 1

    warnings = [
        record for record in caplog.records if record.levelno == logging.WARNING
    ]
    assert warnings, "a cleanup failure must leave a WARNING"
    assert "limpieza" in caplog.text.lower()
    assert PASSWORD not in caplog.text
    assert USERNAME not in caplog.text


# ---------------------------------------------------------------------------
# Failures and blocks never create a session and never leak the password
# ---------------------------------------------------------------------------


def test_failures_and_blocks_never_create_sessions_or_leak_the_password(
    pg_database: Database,
) -> None:
    _create_account(pg_database)

    first = _authenticate(pg_database, password=WRONG_PASSWORD)
    assert first.outcome == INVALID_CREDENTIALS
    assert first.session is None
    assert _count(pg_database, "sessions") == 0

    for _ in range(MAX_ATTEMPTS - 1):
        assert (
            _authenticate(pg_database, password=WRONG_PASSWORD).outcome
            == INVALID_CREDENTIALS
        )

    blocked = _authenticate(pg_database, password=PASSWORD)
    assert blocked.outcome == BLOCKED
    assert blocked.session is None
    assert _count(pg_database, "sessions") == 0

    audit_text = "".join(str(entry) for entry in _audit(pg_database))
    assert PASSWORD not in audit_text
    assert WRONG_PASSWORD not in audit_text
    assert PASSWORD not in repr(first) + repr(blocked)


def test_login_result_is_frozen_and_has_no_password_field() -> None:
    result = LoginResult(outcome=SUCCESS)

    with pytest.raises(FrozenInstanceError):
        result.outcome = INVALID_CREDENTIALS  # type: ignore[misc]

    assert not hasattr(result, "password")
    assert "password" not in repr(result)


def test_audit_failure_on_csrf_denial_uses_write_and_leaves_no_effects(
    pg_database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``_write_login_audit`` (the ``write`` helper) must fail closed too.

    The blocked/invalid-CSRF denials have no business effect and audit with
    ``audit_service.write``; a failure there is translated to
    ``AuditUnavailable`` preserving the cause (H-1), so T15 maps it to ``503``.
    This exercises the helper that the existing ``write_in_transaction`` tests
    do not cover.
    """
    _create_account(pg_database)
    original_error = RuntimeError("audit unavailable")

    def _fail_audit(*args: object, **kwargs: object) -> int:
        raise original_error

    # Only the standalone ``write`` is forced to fail; an invalid CSRF reaches
    # ``_write_login_audit`` before any credential check or attempt insert.
    monkeypatch.setattr(login_service.audit_service, "write", _fail_audit)

    with pytest.raises(AuditUnavailable) as excinfo:
        _authenticate(
            pg_database, csrf_token="invalid", csrf_cookie="invalid"
        )

    assert excinfo.value.__cause__ is original_error

    # The invalid-CSRF denial has no business effect: nothing survives.
    assert _count(pg_database, "login_attempts") == 0
    assert _count(pg_database, "sessions") == 0
    assert _count(pg_database, "audit_log") == 0


def test_audit_failure_propagates_without_creating_a_session(
    pg_database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    _create_account(pg_database)
    original_error = RuntimeError("audit unavailable")

    def _fail_audit(*args: object, **kwargs: object) -> int:
        raise original_error

    monkeypatch.setattr(
        login_service.audit_service, "write_in_transaction", _fail_audit
    )

    # H-1: the audit failure is translated to AuditUnavailable preserving the
    # original exception as its cause, so T15 can map it to 503.
    with pytest.raises(AuditUnavailable) as excinfo:
        _authenticate(pg_database, password=WRONG_PASSWORD)

    assert excinfo.value.__cause__ is original_error

    # The attempt shares the transaction with its audit row: both are rolled
    # back, so no partial failure effect survives (RF-22, TC-020-030).
    assert _count(pg_database, "login_attempts") == 0
    assert _count(pg_database, "sessions") == 0
    assert _count(pg_database, "audit_log") == 0


def test_audit_failure_on_success_rolls_back_attempt_and_session(
    pg_database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    _create_account(pg_database)
    original_error = RuntimeError("audit unavailable")

    def _fail_audit(*args: object, **kwargs: object) -> int:
        raise original_error

    monkeypatch.setattr(
        login_service.audit_service, "write_in_transaction", _fail_audit
    )

    # H-1: the translated domain error preserves the original cause.
    with pytest.raises(AuditUnavailable) as excinfo:
        _authenticate(pg_database)

    assert excinfo.value.__cause__ is original_error

    # Attempt, session and audit are atomic: the audit failure leaves none of
    # them behind and the login is never reported as successful (RF-22).
    assert _count(pg_database, "login_attempts") == 0
    assert _count(pg_database, "sessions") == 0
    assert _count(pg_database, "audit_log") == 0
