"""Password hashing and policy for HU-020 (spec 020, plan §3).

Standard library only (constitution #1): ``hashlib.scrypt`` with a fresh
16-byte salt, a versioned Base64 format and ``hmac.compare_digest``.

This module knows nothing about HTTP, the database, Flask or sessions. It
never logs the password or the stored hash, and ``verify_password`` never
propagates a parsing error.
"""

import base64
import hashlib
import hmac
import secrets

# Centralised scrypt cost parameters (plan §3.1). Tests read them from here.
SCRYPT_N: int = 2**14
SCRYPT_R: int = 8
SCRYPT_P: int = 1
SCRYPT_DKLEN: int = 32
SALT_BYTES: int = 16

# Policy threshold (spec 020 RNF-15; no composition rules are imposed).
MIN_PASSWORD_LENGTH: int = 12

# Stable policy codes returned by ``validate_password`` (plan §3.2).
TOO_SHORT: str = "too_short"
SAME_AS_USERNAME: str = "same_as_username"
SAME_AS_INITIAL: str = "same_as_initial"

_SCHEME: str = "scrypt"


def hash_password(password: str) -> str:
    """Return a versioned scrypt hash with a fresh random salt.

    Format: ``scrypt$n=<n>,r=<r>,p=<p>$<salt_b64>$<digest_b64>`` using
    standard Base64. This function does not enforce the password policy;
    ``validate_password`` owns that decision.
    """
    salt = secrets.token_bytes(SALT_BYTES)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=SCRYPT_DKLEN,
    )
    return (
        f"{_SCHEME}$n={SCRYPT_N},r={SCRYPT_R},p={SCRYPT_P}$"
        f"{base64.b64encode(salt).decode('ascii')}$"
        f"{base64.b64encode(digest).decode('ascii')}"
    )


def verify_password(password: str, stored_hash: str) -> bool:
    """Return ``True`` only when ``password`` matches ``stored_hash``.

    The stored ``n``, ``r`` and ``p`` parameters are used, so hashes created
    with older costs keep verifying after a parameter change. Malformed
    hashes, unknown prefixes, invalid Base64, non-positive parameters and any
    parsing error return ``False`` without raising or revealing the hash.
    """
    try:
        scheme, raw_params, salt_b64, digest_b64 = stored_hash.split("$")
        if scheme != _SCHEME:
            return False
        n, r, p = _parse_params(raw_params)
        salt = base64.b64decode(salt_b64.encode("ascii"), validate=True)
        expected = base64.b64decode(digest_b64.encode("ascii"), validate=True)
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=n,
            r=r,
            p=p,
            dklen=len(expected),
        )
        return hmac.compare_digest(actual, expected)
    except Exception:  # noqa: BLE001 - verification must never propagate
        return False


def validate_password(
    password: str,
    username: str,
    previous_hash: str | None = None,
) -> list[str]:
    """Return the stable policy codes violated by ``password``.

    Codes are returned in this order: ``too_short``, ``same_as_username``,
    ``same_as_initial``. Every applicable violation is reported; an empty
    list means the password is valid. ``previous_hash`` is only checked when
    provided, and an unparsable hash never adds ``same_as_initial``.
    """
    failures: list[str] = []
    if len(password) < MIN_PASSWORD_LENGTH:
        failures.append(TOO_SHORT)
    if password.lower() == username.lower():
        failures.append(SAME_AS_USERNAME)
    if previous_hash is not None and verify_password(password, previous_hash):
        failures.append(SAME_AS_INITIAL)
    return failures


def _parse_params(raw_params: str) -> tuple[int, int, int]:
    """Parse ``n=<n>,r=<r>,p=<p>``; raise on anything else."""
    values: dict[str, int] = {}
    for item in raw_params.split(","):
        key, separator, value = item.partition("=")
        if not separator or not key or not value:
            raise ValueError("malformed scrypt parameters")
        values[key] = int(value)
    if set(values) != {"n", "r", "p"}:
        raise ValueError("unexpected scrypt parameters")
    n = values["n"]
    r = values["r"]
    p = values["p"]
    if n <= 0 or r <= 0 or p <= 0:
        raise ValueError("scrypt parameters must be positive")
    return n, r, p
