"""Password service tests for HU-020 (spec 020, TC-020-006 / TC-020-007).

Plan §3.1/§3.2: scrypt with a versioned format, verification using the
stored parameters, and a policy that returns stable codes instead of
literals. The scrypt parameters are read from ``password_service``; they are
not duplicated in this test.
"""

import base64
import hashlib

import pytest

from consultorio.services import password_service

PASSWORD = "correct horse battery staple"
USERNAME = "admin"


def _parts(stored_hash: str) -> tuple[str, str, str, str]:
    prefix, params, salt_b64, digest_b64 = stored_hash.split("$")
    return prefix, params, salt_b64, digest_b64


def _decode(value: str) -> bytes:
    return base64.b64decode(value.encode("ascii"), validate=True)


def _expected_params() -> str:
    return (
        f"n={password_service.SCRYPT_N},"
        f"r={password_service.SCRYPT_R},"
        f"p={password_service.SCRYPT_P}"
    )


# --- TC-020-006: hash and verification -------------------------------------


def test_hash_does_not_contain_password_and_uses_versioned_format() -> None:
    stored = password_service.hash_password(PASSWORD)

    assert PASSWORD not in stored
    prefix, params, salt_b64, digest_b64 = _parts(stored)
    assert prefix == "scrypt"
    assert params == _expected_params()


def test_hash_salt_and_digest_have_expected_lengths() -> None:
    stored = password_service.hash_password(PASSWORD)
    _, _, salt_b64, digest_b64 = _parts(stored)

    salt = _decode(salt_b64)
    digest = _decode(digest_b64)
    assert len(salt) == password_service.SALT_BYTES
    assert len(digest) == password_service.SCRYPT_DKLEN


def test_two_hashes_of_the_same_password_differ() -> None:
    first = password_service.hash_password(PASSWORD)
    second = password_service.hash_password(PASSWORD)

    assert first != second
    assert _parts(first)[2] != _parts(second)[2]
    assert _parts(first)[3] != _parts(second)[3]


def test_verify_accepts_the_correct_password() -> None:
    stored = password_service.hash_password(PASSWORD)

    assert password_service.verify_password(PASSWORD, stored) is True


def test_verify_rejects_a_wrong_password() -> None:
    stored = password_service.hash_password(PASSWORD)

    assert password_service.verify_password(PASSWORD + "x", stored) is False


def test_verify_uses_the_stored_parameters() -> None:
    """A hash created with other parameters must still verify.

    This proves the parser does not re-derive with module constants; it uses
    the ``n/r/p`` stored in the versioned hash (plan §3.1).
    """
    n = password_service.SCRYPT_N // 2
    r = password_service.SCRYPT_R
    p = password_service.SCRYPT_P
    dklen = password_service.SCRYPT_DKLEN
    salt = b"\x00" * password_service.SALT_BYTES
    digest = hashlib.scrypt(
        PASSWORD.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=dklen
    )
    stored = (
        f"scrypt$n={n},r={r},p={p}$"
        f"{base64.b64encode(salt).decode('ascii')}$"
        f"{base64.b64encode(digest).decode('ascii')}"
    )

    assert password_service.verify_password(PASSWORD, stored) is True


_N = password_service.SCRYPT_N
_R = password_service.SCRYPT_R
_P = password_service.SCRYPT_P
_SALT_B64 = "c2FsdA=="
_DIGEST_B64 = "ZGlnZXN0"


@pytest.mark.parametrize(
    "stored",
    [
        "",
        "scrypt",
        f"scrypt$n={_N},r={_R},p={_P}",
        f"scrypt$n={_N},r={_R},p={_P}${_SALT_B64}",
        f"scrypt$n={_N},r={_R},p={_P}${_SALT_B64}${_DIGEST_B64}",
        f"bcrypt$n={_N},r={_R},p={_P}${_SALT_B64}${_DIGEST_B64}",
        f"scrypt$r={_R},p={_P}${_SALT_B64}${_DIGEST_B64}",
        f"scrypt$n={_N},r={_R}${_SALT_B64}${_DIGEST_B64}",
        f"scrypt$n=x,r={_R},p={_P}${_SALT_B64}${_DIGEST_B64}",
        f"scrypt$n=0,r={_R},p={_P}${_SALT_B64}${_DIGEST_B64}",
        f"scrypt$n={_N},r=0,p={_P}${_SALT_B64}${_DIGEST_B64}",
        f"scrypt$n={_N},r={_R},p=0${_SALT_B64}${_DIGEST_B64}",
        f"scrypt$n={_N},r={_R},p={_P}$%%%${_DIGEST_B64}",
        f"scrypt$n={_N},r={_R},p={_P}${_SALT_B64}$%%%",
    ],
)
def test_verify_rejects_invalid_hashes_without_raising(stored: str) -> None:
    assert password_service.verify_password(PASSWORD, stored) is False


def test_verify_rejects_a_truncated_hash_without_raising() -> None:
    stored = password_service.hash_password(PASSWORD)

    assert password_service.verify_password(PASSWORD, stored[:-5]) is False


# --- TC-020-007: password policy -------------------------------------------


@pytest.mark.parametrize(
    "password",
    ["", "short", "   ", "a" * 11],
)
def test_policy_rejects_passwords_shorter_than_twelve(password: str) -> None:
    assert password_service.validate_password(password, USERNAME) == ["too_short"]


def test_policy_accepts_a_valid_password() -> None:
    assert password_service.validate_password(PASSWORD, USERNAME) == []


def test_policy_rejects_password_equal_to_username_ignoring_case() -> None:
    username = "administrator"

    assert password_service.validate_password(
        "Administrator", username
    ) == ["same_as_username"]
    assert password_service.validate_password(
        "ADMINISTRATOR", username
    ) == ["same_as_username"]


def test_policy_rejects_password_equal_to_the_initial_one() -> None:
    initial = "InitialPassword123"
    previous_hash = password_service.hash_password(initial)

    assert password_service.validate_password(
        initial, USERNAME, previous_hash
    ) == ["same_as_initial"]
    assert password_service.validate_password(
        "AnotherPassword123", USERNAME, previous_hash
    ) == []


def test_policy_ignores_an_invalid_previous_hash() -> None:
    assert password_service.validate_password(
        PASSWORD, USERNAME, "not-a-valid-hash"
    ) == []


def test_policy_without_previous_hash_does_not_block_the_initial_one() -> None:
    initial = "InitialPassword123"

    assert password_service.validate_password(initial, USERNAME, None) == []


def test_policy_returns_all_violations_in_the_stable_order() -> None:
    password = "admin"
    previous_hash = password_service.hash_password(password)

    assert password_service.validate_password(
        password, USERNAME, previous_hash
    ) == ["too_short", "same_as_username", "same_as_initial"]


def test_policy_returns_short_and_username_codes_in_order() -> None:
    assert password_service.validate_password("admin", USERNAME) == [
        "too_short",
        "same_as_username",
    ]
