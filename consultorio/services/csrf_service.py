"""CSRF token helpers for Spec 020 (T11).

Two mechanisms share one contract (plan §5.1, D4):

* ``new_session_token`` / ``validate_session_token`` produce and compare the
  per-session CSRF token stored in ``sessions.csrf_token``. The token is 32
  random URL-safe bytes; validation uses ``hmac.compare_digest`` and never
  raises for missing, empty or foreign input (RF-13, RNF-3).
* ``new_login_token`` / ``validate_login_token`` implement the signed
  double-submit token used by the login form before a session exists. The
  token is ``nonce.signature``, where ``signature`` is the lowercase hex
  HMAC-SHA256 of the nonce under a mandatory secret. Validation requires both
  the hidden field and the cookie nonce and checks the nonce match and the
  signature in constant time (RF-13, RNF-3).

This module has no Flask, HTTP, cookie, database or ``localStorage``
dependency, never logs a nonce, token, signature or secret, and embeds no
default secret (RNF-7). It does not track used nonces: replay prevention
belongs to the session guard (T13/T15).
"""

import hashlib
import hmac
import secrets
from dataclasses import dataclass, field

_TOKEN_BYTES: int = 32


@dataclass(frozen=True)
class LoginToken:
    """A fresh login CSRF token, excluded from ``repr`` (RNF-7)."""

    nonce: str = field(repr=False)
    token: str = field(repr=False)


def new_session_token() -> str:
    """Return a fresh 32-byte URL-safe CSRF token for an authenticated session."""
    return secrets.token_urlsafe(_TOKEN_BYTES)


def validate_session_token(expected: str | None, provided: str | None) -> bool:
    """Return ``True`` only when both session CSRF tokens match exactly.

    Missing, empty or non-``str`` inputs return ``False`` without raising.
    The comparison is constant time (``hmac.compare_digest`` over UTF-8
    bytes), so arbitrary non-ASCII strings are handled without ``TypeError``.
    """
    if not isinstance(expected, str) or not isinstance(provided, str):
        return False
    if not expected or not provided:
        return False
    return hmac.compare_digest(
        expected.encode("utf-8"), provided.encode("utf-8")
    )


def new_login_token(secret: str) -> LoginToken:
    """Return a fresh ``nonce.signature`` login CSRF token.

    ``nonce`` is 32 random URL-safe bytes and ``signature`` is the lowercase
    hex HMAC-SHA256 of the nonce under ``secret`` (64 characters). ``secret``
    is mandatory and must not be blank; ``ValueError`` is raised without
    echoing its value. Whitespace inside the secret is significant: only a
    fully blank secret is rejected, and the exact string is signed.
    """
    key = _require_secret(secret)
    nonce = secrets.token_urlsafe(_TOKEN_BYTES)
    signature = _sign(key, nonce)
    return LoginToken(nonce=nonce, token=f"{nonce}.{signature}")


def validate_login_token(
    token: str | None,
    cookie_nonce: str | None,
    secret: str,
) -> bool:
    """Validate a signed double-submit login CSRF token.

    ``secret`` is mandatory (``ValueError`` when blank). Missing, empty or
    non-``str`` ``token``/``cookie_nonce`` return ``False``. The token must be
    exactly ``nonce.signature`` (one dot, both parts non-empty); both the
    cookie/nonce match and the HMAC-SHA256 signature are compared with
    ``hmac.compare_digest`` and combined without short-circuiting the
    comparisons. Nothing is stored, so replay prevention for sessions stays
    with the guard (T13/T15).
    """
    key = _require_secret(secret)
    if not isinstance(token, str) or not token:
        return False
    if not isinstance(cookie_nonce, str) or not cookie_nonce:
        return False

    nonce, separator, signature = token.partition(".")
    if not separator or not nonce or not signature or "." in signature:
        return False

    nonce_matches = hmac.compare_digest(
        cookie_nonce.encode("utf-8"), nonce.encode("utf-8")
    )
    signature_matches = hmac.compare_digest(
        signature.encode("utf-8"), _sign(key, nonce).encode("utf-8")
    )
    return bool(nonce_matches & signature_matches)


def _require_secret(secret: str) -> bytes:
    """Return the UTF-8 secret bytes or raise ``ValueError`` when blank."""
    if not isinstance(secret, str) or not secret.strip():
        raise ValueError("A non-blank CSRF secret is required.")
    return secret.encode("utf-8")


def _sign(key: bytes, nonce: str) -> str:
    """Return the lowercase hex HMAC-SHA256 of ``nonce`` under ``key``."""
    return hmac.new(key, nonce.encode("utf-8"), hashlib.sha256).hexdigest()
