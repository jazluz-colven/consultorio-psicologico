"""Internal access guard tests for Spec 020 (T13).

Everything runs against a real PostgreSQL schema provided by ``pg_target``
(``TEST_DATABASE_URL`` is mandatory; no ``skip``/``xfail`` and no database
mocks). Every denial is exercised through the real guard and the real
repository; ``monkeypatch`` is used **only** to force the audit insert to fail
and prove that a denial is fail-closed. The injectable UTC clock is frozen so
idle and absolute expirations are deterministic.

Covered: RF-1, RF-7, RF-10, RF-11, RF-12 (authorization only; UI in T17/T18),
RF-19, RNF-3, RNF-14, CL-1, CL-5, CL-10 and D16, plus
TC-020-022/023/024/036/040. N6 adds ``g.access_session``
availability, ``HEAD`` on the safe-method paths, CL-1 with a mutable method, an
empty CSRF token and the explicit safe-method opt-in of ``login_required``.
"""

from datetime import UTC, datetime, timedelta

import pytest
from flask import Blueprint, g, request

from consultorio.content import access_content
from consultorio.errors import PersistenceUnavailable
from consultorio.persistence import access_repository as repository
from consultorio.persistence.access_repository import Account
from consultorio.services import access_time, audit_service, session_service
from consultorio.services.session_service import (
    SESSION_COOKIE_NAME,
    CreatedSession,
)
from consultorio.web.access import (
    INTERNAL_ROLES,
    login_required,
    protect_internal_blueprint,
    safe_next,
)

FIXED = datetime(2026, 11, 18, 10, 0, 0, tzinfo=UTC)
ABSOLUTE_SECONDS = 28800


# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------


@pytest.fixture()
def guard_calls(app) -> list[str]:
    """Register a test blueprint that mimics an internal agenda/018 surface.

    The blueprint is protected **before** ``register_blueprint`` (contract of
    ``protect_internal_blueprint``). ``calls`` records handler executions so a
    denial can be proven to skip the view. Three standalone routes exercise the
    ``login_required`` decorator: default roles, administrator-only and an
    explicit safe-method opt-in.
    """
    calls: list[str] = []

    bp = Blueprint("test_internal_guard", __name__, url_prefix="/guard")

    @bp.get("/")
    def index() -> str:
        calls.append("index")
        return "guard-ok"

    @bp.get("/agenda")
    def agenda() -> str:
        calls.append("agenda")
        return f"agenda:{request.args.get('date', '')}"

    @bp.get("/session")
    def session_identity() -> str:
        # The guard stores the validated SessionContext in ``flask.g`` so the
        # handler can audit its own action without re-reading the database.
        calls.append("session")
        return g.access_session.account.username

    @bp.post("/mutate")
    def mutate() -> str:
        calls.append("mutate")
        return "mutated"

    @bp.get("/rate-limited")
    def rate_limited():
        calls.append("rate-limited")
        return "too many requests", 429

    protect_internal_blueprint(bp)
    app.register_blueprint(bp)

    def standalone() -> str:
        calls.append("standalone")
        return "standalone-ok"

    app.add_url_rule(
        "/guard-standalone",
        endpoint="test_guard_standalone",
        view_func=login_required()(standalone),
        methods=["GET"],
    )

    def administrator_only() -> str:
        calls.append("administrator-only")
        return "administrator-ok"

    app.add_url_rule(
        "/guard-administrator-only",
        endpoint="test_guard_administrator_only",
        view_func=login_required(roles=("administrator",))(administrator_only),
        methods=["GET"],
    )

    def explicit_safe_methods() -> str:
        calls.append("explicit-safe")
        return "explicit-safe-ok"

    # ``login_required`` defaults to ``("GET",)``; callers that accept HEAD or
    # OPTIONS must opt in explicitly. This route documents that contract.
    app.add_url_rule(
        "/guard-explicit-safe",
        endpoint="test_guard_explicit_safe",
        view_func=login_required(methods=("GET", "HEAD", "OPTIONS"))(
            explicit_safe_methods
        ),
        methods=["GET", "HEAD", "OPTIONS"],
    )

    return calls


def _make_account(
    database,
    username: str = "psicologa",
    role: str = "psychologist",
    *,
    must_change_password: bool = False,
) -> Account:
    return repository.insert_account(
        username,
        role,
        "hash-not-a-real-password",
        database,
        must_change_password=must_change_password,
    )


def _make_session(
    database,
    account: Account,
    *,
    now: datetime = FIXED,
    absolute_seconds: int = ABSOLUTE_SECONDS,
) -> CreatedSession:
    return session_service.create(
        account,
        database,
        absolute_seconds=absolute_seconds,
        now=now,
    )


def _get(client, path: str, *, token: str | None = None, at: datetime = FIXED):
    if token is not None:
        client.set_cookie(SESSION_COOKIE_NAME, token)
    with access_time.freeze(at):
        return client.get(path)


def _head(client, path: str, *, token: str | None = None, at: datetime = FIXED):
    if token is not None:
        client.set_cookie(SESSION_COOKIE_NAME, token)
    with access_time.freeze(at):
        return client.head(path)


def _post(
    client,
    path: str,
    *,
    token: str | None = None,
    data: dict[str, str] | None = None,
    at: datetime = FIXED,
):
    if token is not None:
        client.set_cookie(SESSION_COOKIE_NAME, token)
    with access_time.freeze(at):
        return client.post(path, data=data or {})


def _assert_internal_headers(response) -> None:
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Referrer-Policy"] == "no-referrer"


def _audit_rows(database) -> list:
    return audit_service.query(database, limit=1000)


def _assert_denial_audit(
    rows: list,
    *,
    reason: str,
    username: str,
    account_id: int,
) -> None:
    assert len(rows) == 1
    entry = rows[0]
    assert entry.action == "access_denied"
    assert entry.result == "denied"
    assert entry.reason == reason
    assert entry.actor_username == username
    assert entry.actor_account_id == account_id


# ---------------------------------------------------------------------------
# 1. No session -> 401 + message + link + headers, and zero audit rows
# ---------------------------------------------------------------------------


def test_missing_session_returns_401_with_headers_and_no_audit(
    client, database, guard_calls
) -> None:
    response = _get(client, "/guard/")

    assert response.status_code == 401
    body = response.get_data(as_text=True)
    assert access_content.ACCESS_SESSION_EXPIRED in body
    assert "/acceso" in body
    _assert_internal_headers(response)
    assert guard_calls == []
    # RF-16: no identifiable actor -> no audit row is invented.
    assert _audit_rows(database) == []


# ---------------------------------------------------------------------------
# 2. Invalid or expired cookie -> 401 and zero audit rows
# ---------------------------------------------------------------------------


def test_invalid_session_cookie_returns_401_without_audit(
    client, database, guard_calls
) -> None:
    response = _get(client, "/guard/", token="not-a-real-session-token")

    assert response.status_code == 401
    assert access_content.ACCESS_SESSION_EXPIRED in response.get_data(as_text=True)
    _assert_internal_headers(response)
    assert guard_calls == []
    assert _audit_rows(database) == []


def test_absolutely_expired_session_returns_401_without_audit(
    client, database, guard_calls
) -> None:
    account = _make_account(database)
    # Created five minutes ago with a 60 s absolute lifetime: the idle window is
    # still valid but the absolute lifetime already elapsed at FIXED.
    created = _make_session(
        database,
        account,
        now=FIXED - timedelta(minutes=5),
        absolute_seconds=60,
    )

    response = _get(client, "/guard/", token=created.token)

    assert response.status_code == 401
    _assert_internal_headers(response)
    assert guard_calls == []
    assert _audit_rows(database) == []


# ---------------------------------------------------------------------------
# 3. must_change_password GET -> 303 to /cambio-obligatorio, no audit
# ---------------------------------------------------------------------------


def test_must_change_password_get_redirects_without_audit(
    client, database, guard_calls
) -> None:
    account = _make_account(database, must_change_password=True)
    created = _make_session(database, account)

    response = _get(client, "/guard/", token=created.token)

    assert response.status_code == 303
    assert response.headers["Location"] == "/cambio-obligatorio"
    _assert_internal_headers(response)
    assert guard_calls == []
    # A redirect to the forced change is not a denial: nothing is audited.
    assert _audit_rows(database) == []


# ---------------------------------------------------------------------------
# 4. must_change_password POST -> 403 without effects + audited denial
# ---------------------------------------------------------------------------


def test_must_change_password_post_returns_403_and_audits(
    client, database, guard_calls
) -> None:
    account = _make_account(database, must_change_password=True)
    created = _make_session(database, account)

    # A valid CSRF token is sent on purpose: the must-change check must win.
    response = _post(
        client,
        "/guard/mutate",
        token=created.token,
        data={"csrf_token": created.session.csrf_token},
    )

    assert response.status_code == 403
    assert access_content.ACCESS_DENIED in response.get_data(as_text=True)
    _assert_internal_headers(response)
    assert guard_calls == []
    _assert_denial_audit(
        _audit_rows(database),
        reason="must_change_password",
        username="psicologa",
        account_id=account.id,
    )


# ---------------------------------------------------------------------------
# 5. Unauthorized role -> 403 without effects + audited denial
# ---------------------------------------------------------------------------


def test_unauthorized_role_returns_403_and_audits(
    client, database, guard_calls
) -> None:
    account = _make_account(database, username="psicologa", role="psychologist")
    created = _make_session(database, account)

    response = _get(
        client,
        "/guard-administrator-only",
        token=created.token,
    )

    assert response.status_code == 403
    assert access_content.ACCESS_DENIED in response.get_data(as_text=True)
    _assert_internal_headers(response)
    assert guard_calls == []
    _assert_denial_audit(
        _audit_rows(database),
        reason="role_denied",
        username="psicologa",
        account_id=account.id,
    )


# ---------------------------------------------------------------------------
# 6. Both internal roles are authorized
# ---------------------------------------------------------------------------


def test_internal_roles_constant_is_the_contract() -> None:
    assert INTERNAL_ROLES == ("administrator", "psychologist")


def test_administrator_and_psychologist_are_authorized(
    client, database, guard_calls
) -> None:
    for username, role in (
        ("admin", "administrator"),
        ("psicologa", "psychologist"),
    ):
        account = _make_account(database, username=username, role=role)
        created = _make_session(database, account)

        response = _get(client, "/guard/", token=created.token)

        assert response.status_code == 200, role
        assert response.get_data(as_text=True) == "guard-ok"
        _assert_internal_headers(response)

    assert guard_calls == ["index", "index"]


# ---------------------------------------------------------------------------
# 7. CSRF enforcement on mutable methods
# ---------------------------------------------------------------------------


def test_post_without_csrf_returns_403_and_audits(
    client, database, guard_calls
) -> None:
    account = _make_account(database)
    created = _make_session(database, account)

    response = _post(client, "/guard/mutate", token=created.token)

    assert response.status_code == 403
    assert access_content.ACCESS_DENIED in response.get_data(as_text=True)
    _assert_internal_headers(response)
    assert guard_calls == []
    _assert_denial_audit(
        _audit_rows(database),
        reason="csrf_invalid",
        username="psicologa",
        account_id=account.id,
    )


def test_post_with_foreign_csrf_returns_403_and_audits(
    client, database, guard_calls
) -> None:
    account = _make_account(database)
    created = _make_session(database, account)

    other_account = _make_account(database, username="admin", role="administrator")
    other_session = _make_session(database, other_account)

    response = _post(
        client,
        "/guard/mutate",
        token=created.token,
        data={"csrf_token": other_session.session.csrf_token},
    )

    assert response.status_code == 403
    _assert_internal_headers(response)
    assert guard_calls == []
    _assert_denial_audit(
        _audit_rows(database),
        reason="csrf_invalid",
        username="psicologa",
        account_id=account.id,
    )


def test_post_with_valid_csrf_succeeds_without_guard_audit(
    client, database, guard_calls
) -> None:
    account = _make_account(database)
    created = _make_session(database, account)

    response = _post(
        client,
        "/guard/mutate",
        token=created.token,
        data={"csrf_token": created.session.csrf_token},
    )

    assert response.status_code == 200
    assert response.get_data(as_text=True) == "mutated"
    _assert_internal_headers(response)
    assert guard_calls == ["mutate"]
    # The guard never audits business actions; the handler will (T18/T19).
    assert _audit_rows(database) == []


# ---------------------------------------------------------------------------
# 8. No additional date restrictions (TC-020-040, RF-7/RF-11)
# ---------------------------------------------------------------------------


def test_guard_does_not_restrict_past_or_future_dates(
    client, database, guard_calls
) -> None:
    account = _make_account(database)
    created = _make_session(database, account)

    for date in ("2000-01-01", "2099-01-01"):
        response = _get(
            client,
            f"/guard/agenda?date={date}",
            token=created.token,
        )
        assert response.status_code == 200
        assert response.get_data(as_text=True) == f"agenda:{date}"
        _assert_internal_headers(response)

    assert guard_calls == ["agenda", "agenda"]


# ---------------------------------------------------------------------------
# 9. Headers on 200 / 303 / 401 / 403 / 429 (TC-020-036)
# ---------------------------------------------------------------------------


def test_internal_headers_present_on_every_status(
    client, database, guard_calls
) -> None:
    # 401: no session.
    unauthorized = _get(client, "/guard/")
    assert unauthorized.status_code == 401
    _assert_internal_headers(unauthorized)

    # 403: wrong role.
    psychologist = _make_account(database)
    psychologist_session = _make_session(database, psychologist)
    forbidden = _get(
        client,
        "/guard-administrator-only",
        token=psychologist_session.token,
    )
    assert forbidden.status_code == 403
    _assert_internal_headers(forbidden)

    # 200: allowed.
    allowed = _get(client, "/guard/", token=psychologist_session.token)
    assert allowed.status_code == 200
    _assert_internal_headers(allowed)

    # 429: produced by the handler, still carries the privacy headers.
    limited = _get(client, "/guard/rate-limited", token=psychologist_session.token)
    assert limited.status_code == 429
    _assert_internal_headers(limited)

    # 303: forced password change.
    administrator = _make_account(
        database,
        username="admin",
        role="administrator",
        must_change_password=True,
    )
    administrator_session = _make_session(database, administrator)
    redirected = _get(client, "/guard/", token=administrator_session.token)
    assert redirected.status_code == 303
    _assert_internal_headers(redirected)


# ---------------------------------------------------------------------------
# 10. login_required on a standalone route
# ---------------------------------------------------------------------------


def test_login_required_standalone_adds_headers_to_success_and_denial(
    client, database, guard_calls
) -> None:
    denied = _get(client, "/guard-standalone")
    assert denied.status_code == 401
    assert access_content.ACCESS_SESSION_EXPIRED in denied.get_data(as_text=True)
    _assert_internal_headers(denied)
    assert guard_calls == []

    account = _make_account(database)
    created = _make_session(database, account)
    allowed = _get(client, "/guard-standalone", token=created.token)
    assert allowed.status_code == 200
    assert allowed.get_data(as_text=True) == "standalone-ok"
    _assert_internal_headers(allowed)
    assert guard_calls == ["standalone"]


# ---------------------------------------------------------------------------
# 11. safe_next local-only policy
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    ["/interno", "/agenda?date=2026-11-18", "/", "/guard/"],
)
def test_safe_next_accepts_local_paths(value: str) -> None:
    assert safe_next(value) == value


@pytest.mark.parametrize(
    "value",
    [
        "//evil.example",
        "https://evil.example",
        "http://evil.example",
        "\\evil",
        "/\\evil",
        "",
        None,
        "evil.example",
        "javascript:alert(1)",
    ],
)
def test_safe_next_rejects_non_local_values(value: str | None) -> None:
    assert safe_next(value) == "/interno"


def test_safe_next_uses_custom_default() -> None:
    assert safe_next("https://evil.example", default="/seguro") == "/seguro"
    assert safe_next("/interno", default="/seguro") == "/interno"


# ---------------------------------------------------------------------------
# 12. Denial audit contract: actor present, no PII/secret leaked
# ---------------------------------------------------------------------------


def test_denial_audit_records_actor_without_pii(client, database, guard_calls) -> None:
    account = _make_account(database, username="psicologa", role="psychologist")
    created = _make_session(database, account)

    response = _get(
        client,
        "/guard-administrator-only",
        token=created.token,
    )
    assert response.status_code == 403

    rows = _audit_rows(database)
    _assert_denial_audit(
        rows,
        reason="role_denied",
        username="psicologa",
        account_id=account.id,
    )
    entry = rows[0]

    with database.connection() as connection:
        stored = connection.execute(
            """
            SELECT id, occurred_at, actor_account_id, actor_username, action,
                   result, resource_type, resource_id, reason
              FROM audit_log
             WHERE id = %s
            """,
            (entry.id,),
        ).fetchone()

    rendered = " ".join(str(value) for value in stored.values())
    # No session token, CSRF token or password hash is stored or rendered.
    assert created.token not in rendered
    assert created.session.csrf_token not in rendered
    assert "hash-not-a-real-password" not in rendered
    # No patient/clinical fields exist in the audit contract.
    assert stored["resource_type"] is None
    assert stored["resource_id"] is None


# ---------------------------------------------------------------------------
# 13. B1: a denial with an actor is fail-closed when the audit insert fails
# ---------------------------------------------------------------------------


def test_denial_audit_failure_propagates_503_without_effect(
    client, database, guard_calls, monkeypatch
) -> None:
    account = _make_account(database)
    created = _make_session(database, account)

    def _fail_insert(*_args: object, **_kwargs: object) -> int:
        raise PersistenceUnavailable("auditoría no disponible")

    # ``_audit_denial`` uses the strict ``audit_service.write``, which calls the
    # module-level ``insert_audit``. Forcing that insert to fail proves the
    # denial no longer swallows the error (B1).
    monkeypatch.setattr(audit_service, "insert_audit", _fail_insert)

    response = _get(client, "/guard-administrator-only", token=created.token)

    assert response.status_code == 503
    assert guard_calls == []
    assert _audit_rows(database) == []
    # FINDING: this denial comes from a standalone ``login_required`` route, so
    # there is no blueprint ``after_request``. The global
    # ``PersistenceUnavailable`` handler builds the 503 and the internal privacy
    # headers are **not** present on that response. T13 reports this finding
    # instead of adding headers to the error handlers (outside its scope); the
    # ``deny``/success paths of ``login_required`` do carry them.
    assert "Cache-Control" not in response.headers
    assert "Referrer-Policy" not in response.headers


# ---------------------------------------------------------------------------
# 14. N6: ``g.access_session`` is available inside the protected handler
# ---------------------------------------------------------------------------


def test_handler_can_read_g_access_session(client, database, guard_calls) -> None:
    account = _make_account(database)
    created = _make_session(database, account)

    response = _get(client, "/guard/session", token=created.token)

    assert response.status_code == 200
    assert response.get_data(as_text=True) == "psicologa"
    _assert_internal_headers(response)
    assert guard_calls == ["session"]
    assert _audit_rows(database) == []


# ---------------------------------------------------------------------------
# 15. N6: HEAD with ``must_change_password`` redirects without audit
# ---------------------------------------------------------------------------


def test_must_change_password_head_redirects_without_audit(
    client, database, guard_calls
) -> None:
    account = _make_account(database, must_change_password=True)
    created = _make_session(database, account)

    response = _head(client, "/guard/", token=created.token)

    assert response.status_code == 303
    assert response.headers["Location"] == "/cambio-obligatorio"
    _assert_internal_headers(response)
    assert guard_calls == []
    # The forced-change redirect is not a denial: nothing is audited.
    assert _audit_rows(database) == []


# ---------------------------------------------------------------------------
# 16. N6 (CL-1): expired session on a mutable method -> 401 without effect
# ---------------------------------------------------------------------------


def test_expired_session_on_mutable_post_returns_401_without_effect(
    client, database, guard_calls
) -> None:
    account = _make_account(database)
    # Created five minutes ago with a 60 s absolute lifetime: the CSRF token is
    # the real one, but the session is already expired at FIXED.
    created = _make_session(
        database,
        account,
        now=FIXED - timedelta(minutes=5),
        absolute_seconds=60,
    )

    response = _post(
        client,
        "/guard/mutate",
        token=created.token,
        data={"csrf_token": created.session.csrf_token},
    )

    assert response.status_code == 401
    assert access_content.ACCESS_SESSION_EXPIRED in response.get_data(
        as_text=True
    )
    _assert_internal_headers(response)
    assert guard_calls == []
    assert _audit_rows(database) == []


# ---------------------------------------------------------------------------
# 17. N6: an empty ``csrf_token`` on POST -> 403 without effect + audit
# ---------------------------------------------------------------------------


def test_post_with_empty_csrf_returns_403_and_audits(
    client, database, guard_calls
) -> None:
    account = _make_account(database)
    created = _make_session(database, account)

    response = _post(
        client,
        "/guard/mutate",
        token=created.token,
        data={"csrf_token": ""},
    )

    assert response.status_code == 403
    assert access_content.ACCESS_DENIED in response.get_data(as_text=True)
    _assert_internal_headers(response)
    assert guard_calls == []
    _assert_denial_audit(
        _audit_rows(database),
        reason="csrf_invalid",
        username="psicologa",
        account_id=account.id,
    )


# ---------------------------------------------------------------------------
# 18. N6: HEAD on a blueprint-protected route -> 200 + headers
# ---------------------------------------------------------------------------


def test_head_on_protected_blueprint_returns_200_with_headers(
    client, database, guard_calls
) -> None:
    account = _make_account(database)
    created = _make_session(database, account)

    response = _head(client, "/guard/", token=created.token)

    assert response.status_code == 200
    _assert_internal_headers(response)
    assert guard_calls == ["index"]
    assert _audit_rows(database) == []


# ---------------------------------------------------------------------------
# 19. N6: HEAD with ``login_required(methods=("GET", "HEAD", "OPTIONS"))``
# ---------------------------------------------------------------------------


def test_head_on_login_required_explicit_safe_methods_returns_200(
    client, database, guard_calls
) -> None:
    account = _make_account(database)
    created = _make_session(database, account)

    response = _head(client, "/guard-explicit-safe", token=created.token)

    assert response.status_code == 200
    _assert_internal_headers(response)
    assert guard_calls == ["explicit-safe"]
    assert _audit_rows(database) == []
