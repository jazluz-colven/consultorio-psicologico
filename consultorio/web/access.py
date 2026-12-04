"""Internal access guard, role checks and privacy headers for Spec 020 (T13).

This is the single gate for every internal route (Specs 011/012 agenda and the
Spec 018 appointment management). The guard resolves the opaque session cookie
through :mod:`consultorio.services.session_service` — it never reads the
database directly — and then applies, in this mandatory order:

1. **No session** (missing, unknown, revoked, idle or absolutely expired):
   ``401`` with ``ACCESS_SESSION_EXPIRED`` and a link to ``/acceso``. This case
   is **not audited**: RF-16 forbids audit entries without an identifiable
   actor, so no ``anonymous`` placeholder is invented.
2. **``must_change_password``**: a safe ``GET``/``HEAD`` request gets a ``303``
   redirect to ``/cambio-obligatorio`` (this is not a denial and is **not**
   audited); any other method gets ``403`` audited as
   ``must_change_password`` without executing the handler.
3. **Unauthorized role**: ``403`` audited as ``role_denied`` without executing
   the handler.
4. **Invalid CSRF** on a method that is not exempt: ``403`` audited as
   ``csrf_invalid`` without executing the handler.

When every check passes the validated :class:`SessionContext` is stored in
``flask.g.access_session`` and returned so the handler can audit its own
business action.

``methods`` is interpreted as the set of **CSRF-exempt safe methods** (default
``("GET",)``): any request whose method is not in that tuple must carry a valid
``csrf_token`` form field that matches the session CSRF token. The internal
blueprint helper uses ``("GET", "HEAD", "OPTIONS")`` as safe methods.

``audit_action`` is accepted for contract compatibility, but **the guard never
audits a business action**: the handler/service does that (T18/T19) because only
it knows the resource and the real result. The guard only audits denials that
have a loaded :class:`SessionContext` (``role_denied``, ``csrf_invalid`` and a
``must_change_password`` mutable request) through the strict ``write`` mode. If
that audit insert fails, the exception is **not** silenced: it propagates to the
application error handlers (``PersistenceUnavailable`` -> ``503``, any other
failure -> ``500``), so a denial is never reported as successful when its audit
row could not be stored.

Denials and successes carry ``Cache-Control: no-store`` and
``Referrer-Policy: no-referrer`` (RNF-14); ``X-Content-Type-Options`` is left to
the application and is never duplicated here. ``next`` redirections are limited
to local paths by :func:`safe_next` (no open redirects). No token, CSRF value,
password or personal data is logged.
"""

from functools import wraps
from typing import Callable

from flask import (
    Blueprint,
    Response,
    current_app,
    g,
    redirect,
    request,
)

from consultorio.content import access_content
from consultorio.services import audit_service, csrf_service, session_service
from consultorio.services.audit_service import AuditEntry
from consultorio.services.session_service import SessionContext
from consultorio.web.persistence import get_database

INTERNAL_ROLES: tuple[str, ...] = ("administrator", "psychologist")

#: The only methods allowed to reach ``/cambio-obligatorio`` while the account
#: still has ``must_change_password`` set (plan §3.3/§7.3).
_PASSWORD_CHANGE_SAFE_METHODS: frozenset[str] = frozenset({"GET", "HEAD"})

#: Methods treated as CSRF-exempt when a blueprint is protected (plan §5.1).
_BLUEPRINT_SAFE_METHODS: tuple[str, ...] = ("GET", "HEAD", "OPTIONS")

#: Fixed local fallback for the ``next`` policy (plan §7.2, D16).
_DEFAULT_NEXT: str = "/interno"


def current_session() -> SessionContext | None:
    """Resolve the session cookie to a :class:`SessionContext`, or ``None``.

    Reads ``session_service.SESSION_COOKIE_NAME`` from the request, obtains the
    application ``Database`` through ``consultorio.web.persistence`` and defers
    every validation rule to ``session_service.validate`` with the configured
    ``SESSION_IDLE_SECONDS``. It performs no direct SQL and opens no connection
    of its own.
    """
    token = request.cookies.get(session_service.SESSION_COOKIE_NAME)
    database = get_database()
    idle_seconds = int(current_app.config["SESSION_IDLE_SECONDS"])
    return session_service.validate(
        token,
        database,
        idle_seconds=idle_seconds,
    )


def require_session(
    *,
    roles: tuple[str, ...] = INTERNAL_ROLES,
    audit_action: str | None = None,
    methods: tuple[str, ...] = ("GET",),
) -> SessionContext | Response:
    """Authorize the current request and return the validated session.

    On success it stores the :class:`SessionContext` in
    ``flask.g.access_session`` and returns it. On denial it returns the
    :class:`flask.Response` produced by :func:`deny` (or the ``303`` redirect)
    so the caller can return it unchanged without executing the handler.

    ``methods`` lists the CSRF-exempt safe methods; every other method requires a
    valid ``csrf_token``. ``audit_action`` is accepted for API compatibility but
    the guard does not audit business actions — only the denials that have an
    identifiable actor.
    """
    context = current_session()
    if context is None:
        # RF-16: a request without an identifiable actor is never audited.
        return deny("session_expired", 401)

    account = context.account
    method = (request.method or "GET").upper()

    if account.must_change_password:
        if method in _PASSWORD_CHANGE_SAFE_METHODS:
            # Not a denial: the user is redirected to the forced change form.
            return _redirect_to_password_change()
        _audit_denial("must_change_password", context)
        return deny("must_change_password", 403)

    if account.role not in roles:
        _audit_denial("role_denied", context)
        return deny("role_denied", 403)

    if method not in _normalize_methods(methods):
        provided_token = request.form.get("csrf_token")
        if not csrf_service.validate_session_token(
            context.session.csrf_token, provided_token
        ):
            _audit_denial("csrf_invalid", context)
            return deny("csrf_invalid", 403)

    g.access_session = context
    return context


def login_required(
    *,
    roles: tuple[str, ...] = INTERNAL_ROLES,
    audit_action: str | None = None,
    methods: tuple[str, ...] = ("GET",),
) -> Callable:
    """Decorator equivalent to :func:`require_session` for standalone routes.

    Applies the same checks and the same privacy headers to both the successful
    view response and the denials, so a route that is not part of a protected
    blueprint still behaves like an internal one.
    """

    def decorator(view_func: Callable) -> Callable:
        @wraps(view_func)
        def wrapper(*args: object, **kwargs: object) -> Response:
            outcome = require_session(
                roles=roles,
                audit_action=audit_action,
                methods=methods,
            )
            if isinstance(outcome, Response):
                return outcome
            response = current_app.make_response(view_func(*args, **kwargs))
            return _apply_internal_headers(response)

        return wrapper

    return decorator


def protect_internal_blueprint(
    bp: Blueprint, *, audit_action: str | None = None
) -> None:
    """Protect every route of ``bp`` with a ``before_request`` guard.

    Must be called **before** ``app.register_blueprint(bp)``: it registers the
    guard and an ``after_request`` hook that adds ``Cache-Control: no-store``
    and ``Referrer-Policy: no-referrer`` to every response of the blueprint,
    including ``200``, ``303``, ``401``, ``403`` and ``429``. It never adds
    ``X-Content-Type-Options`` (the application owns that header).
    """
    safe_methods = _BLUEPRINT_SAFE_METHODS

    def _guard() -> Response | None:
        outcome = require_session(
            audit_action=audit_action,
            methods=safe_methods,
        )
        if isinstance(outcome, Response):
            return outcome
        return None

    bp.before_request(_guard)
    bp.after_request(_apply_internal_headers)


def deny(reason: str, status: int) -> Response:
    """Return a homogeneous denial response with its status and headers.

    ``401`` renders ``ACCESS_SESSION_EXPIRED`` plus a link to ``/acceso``;
    ``403`` (and any other status) renders ``ACCESS_DENIED``. ``reason`` is part
    of the contract and is kept for audit traceability, but it is never rendered
    and no third-party data or resource existence is disclosed (RF-10, RF-19).
    The privacy headers are always set.
    """
    message = (
        access_content.ACCESS_SESSION_EXPIRED
        if status == 401
        else access_content.ACCESS_DENIED
    )
    body = _denial_body(status, message)
    response = current_app.make_response((body, status))
    response.headers["Content-Type"] = "text/html; charset=utf-8"
    return _apply_internal_headers(response)


def safe_next(value: str | None, *, default: str = _DEFAULT_NEXT) -> str:
    """Return ``value`` only when it is a safe local path, else ``default``.

    Accepts values that start with a single ``/`` (for example ``/interno`` or
    ``/agenda?date=2026-11-18``). Rejects anything else —absolute URLs
    (``https://``, ``http://``), protocol-relative paths (``//evil``),
    backslash tricks (``\\evil``), empty strings and non-strings— and falls back
    to ``default`` so an internal redirect can never leave the site.
    """
    if not isinstance(value, str) or not value:
        return default
    if not value.startswith("/") or value.startswith("//"):
        return default
    if "\\" in value:
        # Backslashes are never part of a local path; reject Windows-style
        # tricks such as ``/\evil`` or ``\\evil``.
        return default
    return value


def _normalize_methods(methods: tuple[str, ...]) -> frozenset[str]:
    """Return the CSRF-exempt methods upper-cased for a robust comparison."""
    return frozenset(str(method).upper() for method in methods)


def _audit_denial(reason: str, context: SessionContext) -> None:
    """Strict audit of a denial with an identifiable actor (RF-16, RF-22).

    Uses ``write`` (not ``write_best_effort``): the denial follows the same
    fail-closed contract as any other audited action. If the insert fails, the
    exception propagates unchanged so the global error handlers map it
    (``PersistenceUnavailable`` -> ``503``, any other failure -> ``500``); the
    failure is never silenced. The entry carries only the closed audit fields:
    no password, hash, token, CSRF value or patient data.
    """
    entry = AuditEntry(
        action="access_denied",
        result="denied",
        reason=reason,
        actor_username=context.account.username,
        actor_account_id=context.account.id,
    )
    audit_service.write(entry, get_database())


def _redirect_to_password_change() -> Response:
    """Return the ``303`` redirect to the forced password change screen."""
    response = redirect("/cambio-obligatorio", code=303)
    return _apply_internal_headers(response)


def _denial_body(status: int, message: str) -> str:
    """Build the minimal denial HTML without extra templates (RF-19).

    Both ``401`` and ``403`` offer the safe ``/acceso`` path (H3/RF-19): with no
    session it renders the login form, and with a valid session it redirects to
    ``/interno``, so the link can never leave the site or reveal a resource. The
    contractual message literal is not changed.
    """
    link = (
        f'<p><a href="/acceso">{access_content.ACCESS_LOGIN_BUTTON}</a></p>'
        if status >= 400
        else ""
    )
    return (
        "<!doctype html>"
        '<html lang="es">'
        '<head><meta charset="utf-8">'
        f"<title>{message}</title></head>"
        f"<body><main><p>{message}</p>{link}</main></body></html>"
    )


def _apply_internal_headers(response: Response) -> Response:
    """Add the RNF-14 privacy headers without duplicating other headers."""
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response
