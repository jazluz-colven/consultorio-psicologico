"""CSRF service tests for Spec 020 (T11).

Pure service tests: no Flask, HTTP, cookies, database, network or
``localStorage``. They do not touch PostgreSQL even though the suite requires
``TEST_DATABASE_URL`` at session start. Covers RF-13, RNF-3 and RNF-7 at the
service level (TC-020-019/020/021 partially; the HTTP 403, audit and route
behavior belongs to T13/T15/T18).
"""

import hashlib
import hmac
import re

import pytest

from consultorio.services.csrf_service import (
    LoginToken,
    new_login_token,
    new_session_token,
    validate_login_token,
    validate_session_token,
)

SECRET = "unit-test-csrf-secret-not-for-production"
URL_SAFE_32_BYTES = re.compile(r"\A[A-Za-z0-9_-]{43}\Z")
HEX_DIGEST_64 = re.compile(r"\A[0-9a-f]{64}\Z")


def _hmac_signature(secret: str, nonce: str) -> str:
    """Independently compute HMAC-SHA256(secret, nonce) as lowercase hex."""
    return hmac.new(
        secret.encode("utf-8"),
        nonce.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


@pytest.fixture()
def login_token() -> LoginToken:
    return new_login_token(SECRET)


# --- Session CSRF token -----------------------------------------------------


def test_new_session_token_is_32_url_safe_bytes_and_unique() -> None:
    first = new_session_token()
    second = new_session_token()

    assert isinstance(first, str)
    assert URL_SAFE_32_BYTES.match(first)
    assert URL_SAFE_32_BYTES.match(second)
    assert first != second


def test_validate_session_token_accepts_the_same_token() -> None:
    token = new_session_token()

    assert validate_session_token(token, token) is True


@pytest.mark.parametrize(
    ("expected", "provided"),
    [
        (None, None),
        (None, "token"),
        ("token", None),
        ("", ""),
        ("", "token"),
        ("token", ""),
        ("a" * 43, "b" * 43),
        ("a" * 43, "a" * 42),
        ("a" * 42, "a" * 43),
        ("a" * 43, " " * 43),
        (123, "token"),
        ("token", 123),
        (b"token", b"token"),
        ("token", object()),
    ],
)
def test_validate_session_token_rejects_invalid_input(
    expected: object, provided: object
) -> None:
    assert validate_session_token(expected, provided) is False  # type: ignore[arg-type]


# --- Login CSRF token -------------------------------------------------------


def test_new_login_token_has_nonce_dot_signature_format() -> None:
    result = new_login_token(SECRET)

    assert isinstance(result, LoginToken)
    nonce, separator, signature = result.token.partition(".")
    assert separator == "."
    assert nonce == result.nonce
    assert URL_SAFE_32_BYTES.match(nonce)
    assert HEX_DIGEST_64.match(signature)
    assert signature == _hmac_signature(SECRET, nonce)


def test_new_login_token_is_unique_per_call() -> None:
    first = new_login_token(SECRET)
    second = new_login_token(SECRET)

    assert first.nonce != second.nonce
    assert first.token != second.token


def test_login_token_repr_hides_nonce_and_token() -> None:
    result = new_login_token(SECRET)
    representation = repr(result)

    assert "LoginToken" in representation
    assert result.nonce not in representation
    assert result.token not in representation


def test_validate_login_token_accepts_matching_field_and_cookie(
    login_token: LoginToken,
) -> None:
    assert (
        validate_login_token(login_token.token, login_token.nonce, SECRET)
        is True
    )


@pytest.mark.parametrize(
    "token",
    [
        None,
        "",
        "nodot",
        ".signature",
        "nonce.",
        "a.b.c",
        ".",
        "..",
        123,
        b"nonce.signature",
    ],
)
def test_validate_login_token_rejects_malformed_token(
    login_token: LoginToken, token: object
) -> None:
    assert (
        validate_login_token(  # type: ignore[arg-type]
            token, login_token.nonce, SECRET
        )
        is False
    )


@pytest.mark.parametrize("cookie_nonce", [None, "", "foreign-nonce", 123])
def test_validate_login_token_rejects_missing_empty_or_foreign_cookie(
    login_token: LoginToken, cookie_nonce: object
) -> None:
    assert (
        validate_login_token(  # type: ignore[arg-type]
            login_token.token, cookie_nonce, SECRET
        )
        is False
    )


def test_validate_login_token_rejects_a_tampered_signature(
    login_token: LoginToken,
) -> None:
    nonce, _, signature = login_token.token.partition(".")
    replacement = "0" if signature[0] != "0" else "1"
    tampered = f"{nonce}.{replacement}{signature[1:]}"

    assert validate_login_token(tampered, nonce, SECRET) is False


def test_validate_login_token_rejects_a_different_secret(
    login_token: LoginToken,
) -> None:
    assert (
        validate_login_token(
            login_token.token, login_token.nonce, "another-secret"
        )
        is False
    )


def test_validate_login_token_rejects_a_cookie_from_another_token() -> None:
    first = new_login_token(SECRET)
    second = new_login_token(SECRET)

    assert validate_login_token(first.token, second.nonce, SECRET) is False
    assert validate_login_token(second.token, first.nonce, SECRET) is False


# --- Mandatory secret -------------------------------------------------------


@pytest.mark.parametrize("secret", ["", "   ", "\t", "\n\t "])
def test_new_login_token_requires_a_non_blank_secret(secret: str) -> None:
    with pytest.raises(ValueError) as excinfo:
        new_login_token(secret)

    message = str(excinfo.value)
    assert message.strip()
    if secret:
        assert secret not in message


def test_new_login_token_requires_a_secret_value() -> None:
    with pytest.raises(ValueError):
        new_login_token(None)  # type: ignore[arg-type]


@pytest.mark.parametrize("secret", ["", "   ", "\t"])
def test_validate_login_token_requires_a_non_blank_secret(
    secret: str,
) -> None:
    result = new_login_token(SECRET)

    with pytest.raises(ValueError) as excinfo:
        validate_login_token(result.token, result.nonce, secret)

    message = str(excinfo.value)
    assert message.strip()
    if secret:
        assert secret not in message


def test_validate_login_token_requires_a_secret_value() -> None:
    result = new_login_token(SECRET)

    with pytest.raises(ValueError):
        validate_login_token(  # type: ignore[arg-type]
            result.token, result.nonce, None
        )


# --- Unicode and whitespace edge cases -------------------------------------


def test_unicode_secret_is_supported_consistently() -> None:
    secret = "clave-ñ-é-秘密"
    result = new_login_token(secret)

    assert validate_login_token(result.token, result.nonce, secret) is True


def test_secret_whitespace_is_signed_exactly_and_not_trimmed() -> None:
    secret = "  secreto con espacios internos  "
    result = new_login_token(secret)
    nonce, _, signature = result.token.partition(".")

    assert signature == _hmac_signature(secret, nonce)
    assert signature != _hmac_signature(secret.strip(), nonce)
    assert validate_login_token(result.token, result.nonce, secret) is True
    assert (
        validate_login_token(result.token, result.nonce, secret.strip())
        is False
    )
