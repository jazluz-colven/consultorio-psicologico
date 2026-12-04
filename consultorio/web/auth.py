"""Public access routes for Spec 020 (T15).

This blueprint is the real entry point of the internal area:

* ``GET /acceso`` is public. When a valid session already exists it answers
  ``303`` to ``/interno`` (or ``/cambio-obligatorio`` while the account still
  has ``must_change_password``); otherwise it renders the login form with a
  fresh signed double-submit CSRF token (``csrf_service.new_login_token``). A
  missing, unknown or expired cookie is a plain ``200`` with the form, never a
  ``401``.
* ``POST /acceso`` authenticates through ``login_service.authenticate`` and maps
  its stable outcome to the contract of plan §7.3: ``303`` on success, ``401``
  for invalid credentials, ``429`` for an active lockout, ``403`` for an invalid
  login CSRF and ``503`` when persistence/audit is unavailable (RF-22/CL-11).
  The route never audits again: ``login_service`` owns the login audit.

The login CSRF nonce travels in the ``consultorio_csrf`` cookie
(``HttpOnly=False``, ``SameSite=Lax``, ``Secure`` from configuration, ``Path=/``,
no ``Domain`` and no ``Max-Age``) and in the hidden form field; the service
checks that both match and that the signature is valid. On success the opaque
session token travels in the ``consultorio_session`` cookie with
``HttpOnly=True``, the same ``SameSite``/``Secure``/``Path`` policy and no
``Domain``/``Max-Age``. No CSRF token is generated in the browser, nothing is
stored in ``localStorage`` and no secret, password, token or patient data is
logged (RNF-2, RNF-7).

Every response of the blueprint, including ``200``/``303``/``401``/``403``/
``429``/``503``, carries ``Cache-Control: no-store`` and
``Referrer-Policy: no-referrer`` (RNF-14). Two domain errors from
``consultorio.errors`` are mapped to ``503``: ``PersistenceUnavailable`` (real
driver outages translated by the persistence layer) and ``AuditUnavailable``
(an audit write failure translated by ``login_service``, H-1). Only those two
classes are caught; a generic ``Exception`` is never captured, so configuration
or programming errors (for example a blank CSRF secret) keep propagating and
are not presented as an operational outage.
"""

from flask import (
    Blueprint,
    Response,
    current_app,
    g,
    make_response,
    redirect,
    render_template,
    request,
)

from consultorio.content import access_content
from consultorio.errors import AuditUnavailable, PersistenceUnavailable
from consultorio.services import (
    access_service,
    audit_service,
    csrf_service,
    login_service,
    session_service,
)
from consultorio.services.access_service import (
    CHANGE_SESSION_EXPIRED,
    CHANGE_SUCCESS,
    INVALID_CURRENT_PASSWORD,
    PASSWORD_MISMATCH,
)
from consultorio.services.audit_service import AuditEntry
from consultorio.services.home_service import find_nav_item, get_home_view
from consultorio.services.login_service import (
    BLOCKED,
    CSRF_INVALID,
    INVALID_CREDENTIALS,
    SUCCESS,
)
from consultorio.services.password_service import (
    SAME_AS_INITIAL,
    SAME_AS_USERNAME,
    TOO_SHORT,
)
from consultorio.services.session_service import (
    SESSION_COOKIE_NAME,
    SessionContext,
)
from consultorio.web.access import current_session, deny, login_required
from consultorio.web.persistence import get_database

bp = Blueprint("auth", __name__)

#: Double-submit cookie used only by the login form (plan §5.1).
CSRF_COOKIE_NAME: str = "consultorio_csrf"

#: Contractual destinations (plan §7.2).
LOGIN_PATH: str = "/acceso"
LOGOUT_PATH: str = "/salir"
INTERNAL_PATH: str = "/interno"
PASSWORD_CHANGE_PATH: str = "/cambio-obligatorio"

#: Fixed marker used by ``/salir`` to surface the D18 notice on the login page.
LOGOUT_NOTICE_PARAM: str = "notice"
LOGOUT_NOTICE_FAILED: str = "logout_failed"

#: Only whitelisted markers map to an existing literal; user input is never
#: echoed and no new copy is introduced (D18, RNF-7).
_NOTICE_MESSAGES: dict[str, str] = {
    LOGOUT_NOTICE_FAILED: access_content.ACCESS_OPERATION_FAILED,
}

#: Stable violation code -> contractual literal (plan §3.2/§7.3). No new copy.
_VIOLATION_MESSAGES: dict[str, str] = {
    INVALID_CURRENT_PASSWORD: access_content.ACCESS_INVALID_CREDENTIALS,
    PASSWORD_MISMATCH: access_content.ACCESS_PASSWORD_MISMATCH,
    TOO_SHORT: access_content.ACCESS_PASSWORD_TOO_SHORT,
    SAME_AS_USERNAME: access_content.ACCESS_PASSWORD_SAME_AS_USERNAME,
    SAME_AS_INITIAL: access_content.ACCESS_PASSWORD_SAME_AS_INITIAL,
}


def _csrf_secret() -> str:
    """Return the CSRF secret, falling back to ``SECRET_KEY`` (plan §5.1)."""
    return (
        current_app.config.get("CSRF_SECRET")
        or current_app.config.get("SECRET_KEY")
        or ""
    )


def _cookie_secure() -> bool:
    """Return the configured ``Secure`` flag for the access cookies (RNF-2)."""
    return bool(current_app.config["SESSION_COOKIE_SECURE"])


def _render_login(
    *,
    username: str = "",
    error: str | None = None,
    notice: str | None = None,
    status: int = 200,
) -> Response:
    """Render the login form with a fresh CSRF token and its nonce cookie.

    A new signed token is generated on every render (initial form, ``401``,
    ``429`` and ``503``) so a previous token is never reused. The user is only
    used to refill the field; the password is never echoed back.
    """
    token = csrf_service.new_login_token(_csrf_secret())
    response = make_response(
        render_template(
            "auth/login.html",
            view=get_home_view(),
            page_title=access_content.ACCESS_PAGE_TITLE,
            label_username=access_content.ACCESS_LABEL_USERNAME,
            label_password=access_content.ACCESS_LABEL_PASSWORD,
            login_button=access_content.ACCESS_LOGIN_BUTTON,
            username=username,
            error=error,
            notice=notice,
            csrf_token=token.token,
        )
    )
    response.status_code = status
    response.set_cookie(
        CSRF_COOKIE_NAME,
        token.nonce,
        httponly=False,
        samesite="Lax",
        secure=_cookie_secure(),
        path="/",
    )
    return response


def _violation_messages(violations: tuple[str, ...]) -> list[str]:
    """Map stable violation codes to the contractual literals, in order.

    Every rejected rule is shown at once (plan §3.2). Unknown codes are ignored
    rather than echoed, so the web layer can never render an internal code.
    """
    messages: list[str] = []
    for code in violations:
        message = _VIOLATION_MESSAGES.get(code)
        if message is not None and message not in messages:
            messages.append(message)
    return messages


def _render_change_password(
    *,
    csrf_token: str,
    errors: list[str] | None = None,
    status: int = 200,
) -> Response:
    """Render the forced change form with its policy and current CSRF token.

    The session CSRF token is reused (it is rotated only on success); no new
    cookie is issued and the password is never echoed back. The policy shows the
    three existing contractual literals, so no new copy is introduced.
    """
    response = make_response(
        render_template(
            "auth/change_password.html",
            view=get_home_view(),
            page_title=access_content.ACCESS_PASSWORD_CHANGE_TITLE,
            notice=access_content.ACCESS_PASSWORD_CHANGE_NOTICE,
            label_current=access_content.ACCESS_LABEL_CURRENT_PASSWORD,
            label_new=access_content.ACCESS_LABEL_NEW_PASSWORD,
            label_repeat=access_content.ACCESS_LABEL_REPEAT_PASSWORD,
            button=access_content.ACCESS_PASSWORD_CHANGE_BUTTON,
            policy_too_short=access_content.ACCESS_PASSWORD_TOO_SHORT,
            policy_same_as_username=access_content.ACCESS_PASSWORD_SAME_AS_USERNAME,
            policy_same_as_initial=access_content.ACCESS_PASSWORD_SAME_AS_INITIAL,
            errors=errors or [],
            csrf_token=csrf_token,
        )
    )
    response.status_code = status
    return response


def _audit_csrf_denial(context: SessionContext) -> None:
    """Audit a CSRF denial with the identifiable actor (RF-16, RF-22).

    The change route is outside the protected blueprint, so it mirrors the
    guard: strict ``write``, no invented actor, no secret in the entry. A failed
    insert propagates (the denial is never reported as successful without its
    audit row).
    """
    audit_service.write(
        AuditEntry(
            action="access_denied",
            result="denied",
            reason="csrf_invalid",
            actor_username=context.account.username,
            actor_account_id=context.account.id,
        ),
        get_database(),
    )


@bp.after_request
def _privacy_headers(response: Response) -> Response:
    """Add the RNF-14 headers to every response of the access blueprint."""
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@bp.get("/acceso")
def login_form() -> Response:
    """Show the login form, or redirect an already authenticated session.

    The session is resolved through the shared guard (``current_session``); no
    new session is created here. ``must_change_password`` sends the person to
    the forced change screen, otherwise to the internal landing (plan §7.2).
    """
    context = current_session()
    if context is not None:
        target = (
            PASSWORD_CHANGE_PATH
            if context.account.must_change_password
            else INTERNAL_PATH
        )
        return redirect(target, code=303)
    # Only a whitelisted fixed marker is shown; anything else is ignored.
    notice = _NOTICE_MESSAGES.get(request.args.get(LOGOUT_NOTICE_PARAM, ""))
    return _render_login(notice=notice)


@bp.post("/acceso")
def login_submit() -> Response:
    """Authenticate the submitted credentials and map the outcome to HTTP.

    The login service validates the signed CSRF pair first, so an invalid token
    never verifies credentials and never creates an attempt or session. An
    invalid login CSRF answers ``403`` with ``ACCESS_DENIED`` and no form
    re-render; invalid credentials and an active lockout re-render the form with
    their contractual message and a fresh CSRF token. A persistence or audit
    outage (``PersistenceUnavailable`` or ``AuditUnavailable``) is fail-closed:
    the service already rolled the attempt/session/audit back, so the route
    answers ``503`` with ``ACCESS_OPERATION_FAILED`` and no session cookie. Only
    these two domain errors are caught (H-1); a generic ``Exception`` is not,
    and the log records only ``type(exc).__name__``, never the message, DSN,
    username, password or token.
    """
    username = request.form.get("username", "")
    password = request.form.get("password", "")
    csrf_token = request.form.get("csrf_token")
    csrf_cookie = request.cookies.get(CSRF_COOKIE_NAME)

    try:
        result = login_service.authenticate(
            username,
            password,
            get_database(),
            csrf_token=csrf_token,
            csrf_cookie=csrf_cookie,
            csrf_secret=_csrf_secret(),
            absolute_seconds=int(
                current_app.config["SESSION_ABSOLUTE_SECONDS"]
            ),
            max_attempts=int(current_app.config["LOGIN_MAX_ATTEMPTS"]),
            window_seconds=int(current_app.config["LOGIN_WINDOW_SECONDS"]),
        )
    except (PersistenceUnavailable, AuditUnavailable) as exc:
        # Only the exception class is logged: never its message, the DSN, the
        # username, the password or a token (RNF-7).
        current_app.logger.warning(
            "Acceso no completado por persistencia/auditoría no disponible "
            "(error=%s).",
            type(exc).__name__,
        )
        return _render_login(
            username=username,
            error=access_content.ACCESS_OPERATION_FAILED,
            status=503,
        )

    if (
        result.outcome == SUCCESS
        and result.session is not None
        and result.account is not None
    ):
        target = (
            PASSWORD_CHANGE_PATH
            if result.account.must_change_password
            else INTERNAL_PATH
        )
        response = redirect(target, code=303)
        response.set_cookie(
            SESSION_COOKIE_NAME,
            result.session.token,
            httponly=True,
            samesite="Lax",
            secure=_cookie_secure(),
            path="/",
        )
        return response

    if result.outcome == INVALID_CREDENTIALS:
        return _render_login(
            username=username,
            error=access_content.ACCESS_INVALID_CREDENTIALS,
            status=401,
        )

    if result.outcome == BLOCKED:
        return _render_login(
            username=username,
            error=access_content.ACCESS_ACCOUNT_LOCKED,
            status=429,
        )

    if result.outcome == CSRF_INVALID:
        # The service already audited the denial with the submitted identifier.
        return deny("csrf_invalid", 403)

    # Unknown outcome: fail closed without leaking anything.
    return deny("csrf_invalid", 403)


@bp.get(PASSWORD_CHANGE_PATH)
def password_change_form() -> Response:
    """Show the forced change form while the account still has the mark.

    No session -> ``401`` (the same body and link as the guard). A session
    without ``must_change_password`` has nothing to change here and is sent to
    ``/interno`` with ``303``. The form is rendered with the session CSRF token;
    the route is intentionally **outside** the protected blueprint so the mark
    cannot create a ``303 /cambio-obligatorio`` loop (N3).
    """
    context = current_session()
    if context is None:
        return deny("session_expired", 401)
    if not context.account.must_change_password:
        return redirect(INTERNAL_PATH, code=303)
    return _render_change_password(csrf_token=context.session.csrf_token)


@bp.post(PASSWORD_CHANGE_PATH)
def password_change_submit() -> Response:
    """Validate and apply the forced change, rotating the session atomically.

    The session and the mark are checked first (``401``/``303``). An invalid
    session CSRF is ``403`` and is audited like the guard. Every password rule
    is evaluated at once; a violation re-renders the form with all contractual
    messages and ``400``, changing nothing and auditing
    ``password_change/failure``. A successful change sets the rotated session
    cookie and redirects to ``/interno`` with ``303``. A persistence/audit
    outage is fail-closed: the service already rolled back, the route answers
    ``503`` with ``ACCESS_OPERATION_FAILED`` and no cookie, and only the
    exception class is logged (never a password, hash or token).
    """
    context = current_session()
    if context is None:
        return deny("session_expired", 401)
    if not context.account.must_change_password:
        return redirect(INTERNAL_PATH, code=303)

    provided_token = request.form.get("csrf_token")
    if not csrf_service.validate_session_token(
        context.session.csrf_token, provided_token
    ):
        _audit_csrf_denial(context)
        return deny("csrf_invalid", 403)

    try:
        result = access_service.change_password(
            context.account,
            context.session.token_hash,
            request.form.get("current_password", ""),
            request.form.get("new_password", ""),
            request.form.get("repeat_password", ""),
            get_database(),
        )
    except (PersistenceUnavailable, AuditUnavailable) as exc:
        current_app.logger.warning(
            "Cambio de contraseña no completado por persistencia/auditoría "
            "no disponible (error=%s).",
            type(exc).__name__,
        )
        return _render_change_password(
            csrf_token=context.session.csrf_token,
            errors=[access_content.ACCESS_OPERATION_FAILED],
            status=503,
        )

    if result.outcome == CHANGE_SUCCESS and result.session is not None:
        response = redirect(INTERNAL_PATH, code=303)
        response.set_cookie(
            SESSION_COOKIE_NAME,
            result.session.token,
            httponly=True,
            samesite="Lax",
            secure=_cookie_secure(),
            path="/",
        )
        return response

    if result.outcome == CHANGE_SESSION_EXPIRED:
        return deny("session_expired", 401)

    # ``CHANGE_INVALID`` (or any unknown outcome) fails closed without effects.
    return _render_change_password(
        csrf_token=context.session.csrf_token,
        errors=_violation_messages(result.violations),
        status=400,
    )


def _delete_session_cookie(response: Response) -> None:
    """Expire the session cookie on the client with the same attributes.

    ``HttpOnly``, ``SameSite=Lax``, ``Path=/`` and the configured ``Secure``
    flag mirror the cookie written on login, and no ``Domain`` is set, so the
    browser removes exactly the cookie this application created (RF-4, NRF-2).
    """
    response.set_cookie(
        SESSION_COOKIE_NAME,
        "",
        max_age=0,
        expires=0,
        httponly=True,
        samesite="Lax",
        secure=_cookie_secure(),
        path="/",
    )


def _logout_failed_response() -> Response:
    """Return the D18 response when the logout cannot be completed server-side.

    The cookie is expired and the login page is reached with the fixed
    ``logout_failed`` marker, so the existing ``ACCESS_OPERATION_FAILED`` literal
    is shown. No audit is written: the failure is not a success and, when the
    session could not even be resolved, there is no identifiable actor (D18,
    RF-16, RF-22).
    """
    response = redirect(
        f"{LOGIN_PATH}?{LOGOUT_NOTICE_PARAM}={LOGOUT_NOTICE_FAILED}",
        code=303,
    )
    _delete_session_cookie(response)
    return response


@bp.get(INTERNAL_PATH)
@login_required(methods=("GET", "HEAD", "OPTIONS"))
def internal_home() -> Response:
    """Render the minimal internal landing for a fully authorized session.

    The route is protected by the shared guard, so it is ``401`` without a
    session, ``303 /cambio-obligatorio`` while the mark is active and ``403``
    for a role outside the internal set. It shows only the session-scoped
    logout form (with the session CSRF token) and a safe link home; it never
    lists patients or appointments, which belong to the Spec 018 management
    area (D15).
    """
    context: SessionContext = g.access_session
    view = get_home_view()
    home_item = find_nav_item("/") or view.nav[0]
    return make_response(
        render_template(
            "auth/internal_home.html",
            view=view,
            page_title=access_content.ACCESS_PAGE_TITLE,
            logout_button=access_content.ACCESS_LOGOUT_BUTTON,
            home_label=home_item.label,
            home_url=home_item.url,
            csrf_token=context.session.csrf_token,
        )
    )


@bp.post(LOGOUT_PATH)
def logout() -> Response:
    """Revoke the current session, delete its cookie and audit the logout.

    ``/salir`` intentionally lives in the public ``auth`` blueprint (outside the
    protected one) so it stays usable while ``must_change_password`` is active
    (N3). It resolves the cookie with the shared guard. A missing session is
    ``401``; an invalid session CSRF is ``403`` audited as ``csrf_invalid`` with
    the identifiable actor.

    Only the **current** session is revoked (RF-4, CL-12). The audit is the
    only RF-22 best-effort exception: if it fails, the revocation and the cookie
    deletion still happen and a warning without secrets is logged. If the
    database cannot resolve the session or revoke it (D18), the cookie is still
    deleted, no false success audit is written, and the redirect carries the
    fixed ``logout_failed`` marker so the login page shows the existing
    ``ACCESS_OPERATION_FAILED`` literal. The session cookie is expired with the
    same attributes it was created with.
    """
    try:
        context = current_session()
    except PersistenceUnavailable as exc:
        # The session could not even be resolved, so there is no identifiable
        # actor and no real success to audit (D18, RF-16, RF-22). Only the
        # exception class is logged: never the message, DSN, token or CSRF.
        current_app.logger.warning(
            "Cierre de sesión no completado al resolver la sesión (error=%s).",
            type(exc).__name__,
        )
        return _logout_failed_response()

    if context is None:
        return deny("session_expired", 401)

    provided_token = request.form.get("csrf_token")
    if not csrf_service.validate_session_token(
        context.session.csrf_token, provided_token
    ):
        _audit_csrf_denial(context)
        return deny("csrf_invalid", 403)

    revoke_failed = False
    try:
        session_service.revoke(context.session.id, get_database())
    except Exception as exc:  # noqa: BLE001 - D18: never block the logout
        revoke_failed = True
        # Only the class is logged: never the message, token or exception data.
        current_app.logger.warning(
            "Cierre de sesión no completado en servidor (error=%s).",
            type(exc).__name__,
        )

    if not revoke_failed:
        # RF-22 best-effort: a failed audit must not undo the revocation.
        audit_service.write_best_effort(
            AuditEntry(
                action="logout",
                result="success",
                actor_username=context.account.username,
                actor_account_id=context.account.id,
            ),
            get_database(),
        )

    if revoke_failed:
        return _logout_failed_response()

    response = redirect(LOGIN_PATH, code=303)
    _delete_session_cookie(response)
    return response
