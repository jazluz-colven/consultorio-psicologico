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
    make_response,
    redirect,
    render_template,
    request,
)

from consultorio.content import access_content
from consultorio.errors import AuditUnavailable, PersistenceUnavailable
from consultorio.services import csrf_service, login_service
from consultorio.services.home_service import get_home_view
from consultorio.services.login_service import (
    BLOCKED,
    CSRF_INVALID,
    INVALID_CREDENTIALS,
    SUCCESS,
)
from consultorio.services.session_service import SESSION_COOKIE_NAME
from consultorio.web.access import current_session, deny
from consultorio.web.persistence import get_database

bp = Blueprint("auth", __name__)

#: Double-submit cookie used only by the login form (plan §5.1).
CSRF_COOKIE_NAME: str = "consultorio_csrf"

#: Contractual destinations (plan §7.2). ``/cambio-obligatorio`` is created by
#: T16; this task only emits the ``Location`` header.
INTERNAL_PATH: str = "/interno"
PASSWORD_CHANGE_PATH: str = "/cambio-obligatorio"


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
    return _render_login()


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
