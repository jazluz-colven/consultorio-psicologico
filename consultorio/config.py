import os
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

_DEFAULT_AUTOMATION_TIMEOUT_SECONDS: float = 3.0
_DEFAULT_DATABASE_MAX_CONNECTIONS: int = 5
_DEFAULT_DATABASE_CONNECT_TIMEOUT: float = 10.0
_DEFAULT_DATABASE_ACQUIRE_TIMEOUT: float = 5.0
_DEFAULT_DATABASE_STATEMENT_TIMEOUT_MS: int = 15000

# Spec 020 (plan 9.3): validated access-security thresholds. Unlike the
# operational DATABASE_* limits, an invalid access setting aborts the load:
# a silent fallback could weaken sessions, login lockout or CSRF.
_DEFAULT_SESSION_IDLE_SECONDS: int = 1800
_DEFAULT_SESSION_ABSOLUTE_SECONDS: int = 28800
_DEFAULT_LOGIN_MAX_ATTEMPTS: int = 5
_DEFAULT_LOGIN_WINDOW_SECONDS: int = 900
_DEFAULT_AUDIT_RETENTION_DAYS: int = 365
_TRUE_BOOLEAN_VALUES: frozenset[str] = frozenset({"true", "1", "yes", "on"})
_FALSE_BOOLEAN_VALUES: frozenset[str] = frozenset(
    {"false", "0", "no", "off"}
)

_LOCAL_DATABASE_HOSTS: frozenset[str] = frozenset(
    {"localhost", "127.0.0.1", "::1"}
)
_REQUIRED_TLS_SSLMODES: frozenset[str] = frozenset(
    {"require", "verify-ca", "verify-full"}
)


def _parse_timeout_seconds(raw: str) -> float:
    try:
        parsed = float(raw)
    except ValueError:
        return _DEFAULT_AUTOMATION_TIMEOUT_SECONDS
    return parsed if parsed > 0 else _DEFAULT_AUTOMATION_TIMEOUT_SECONDS


def _parse_positive_int(raw: str, default: int) -> int:
    """Fall back to a safe default for invalid or non-positive limits."""
    try:
        parsed = int(raw.strip())
    except (TypeError, ValueError):
        return default
    return parsed if parsed > 0 else default


def _parse_positive_float(raw: str, default: float) -> float:
    """Fall back to a safe default for invalid or non-positive timeouts."""
    try:
        parsed = float(raw.strip())
    except (TypeError, ValueError):
        return default
    return parsed if parsed > 0 else default


def _parse_required_positive_int(name: str, default: int) -> int:
    """Read a positive integer or abort the load (spec 020 plan 9.3).

    An absent variable keeps the documented default. A defined but empty,
    non-integer, zero or negative value raises ``ValueError`` instead of
    falling back silently. Messages never include secret values.
    """
    raw = os.environ.get(name)
    if raw is None:
        return default
    value = raw.strip()
    if not value:
        raise ValueError(f"{name} debe ser un entero positivo.")
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} debe ser un entero positivo.") from exc
    if parsed <= 0:
        raise ValueError(f"{name} debe ser un entero positivo.")
    return parsed


def _parse_required_bool(name: str, default: bool) -> bool:
    """Read a common boolean spelling or abort the load (spec 020 plan 9.3)."""
    raw = os.environ.get(name)
    if raw is None:
        return default
    value = raw.strip().lower()
    if value in _TRUE_BOOLEAN_VALUES:
        return True
    if value in _FALSE_BOOLEAN_VALUES:
        return False
    raise ValueError(
        f"{name} debe ser un booleano: true/false, 1/0, yes/no u on/off."
    )


def _validate_postgres_tls(database_url: str) -> None:
    """Require TLS for non-local PostgreSQL DSNs without exposing the DSN."""
    if not database_url:
        return
    try:
        parsed = urlsplit(database_url)
    except ValueError as exc:
        raise ValueError("DATABASE_URL no es una URL válida.") from exc
    if parsed.scheme not in {"postgresql", "postgres"}:
        raise ValueError(
            "DATABASE_URL debe usar el esquema postgresql:// o postgres://."
        )
    if parsed.hostname in _LOCAL_DATABASE_HOSTS:
        return
    sslmode = parse_qs(parsed.query).get("sslmode", [""])[0].strip().lower()
    if sslmode not in _REQUIRED_TLS_SSLMODES:
        raise ValueError(
            "DATABASE_URL de un host no local exige sslmode=require, "
            "verify-ca o verify-full."
        )


class Config:
    BASE_DIR: Path = Path(__file__).resolve().parent.parent
    STATIC_DIR: Path = BASE_DIR / "static"
    TEMPLATES_DIR: Path = BASE_DIR / "templates"
    # HU-019 D2: DSN por entorno; nunca se registra ni se expone. Vacío no
    # aborta el arranque (RF-22): las rutas de persistencia responderán
    # indisponibilidad.
    DATABASE_URL: str = os.environ.get("DATABASE_URL", "")
    # HU-019 D2/D3: protecciones operativas, no umbrales de negocio. Un valor
    # inválido o no positivo cae al default seguro (misma estrategia que
    # AUTOMATION_TIMEOUT_SECONDS) para no impedir el arranque por una variable
    # operativa mal escrita.
    DATABASE_MAX_CONNECTIONS: int = _parse_positive_int(
        os.environ.get("DATABASE_MAX_CONNECTIONS", ""),
        _DEFAULT_DATABASE_MAX_CONNECTIONS,
    )
    DATABASE_CONNECT_TIMEOUT: float = _parse_positive_float(
        os.environ.get("DATABASE_CONNECT_TIMEOUT", ""),
        _DEFAULT_DATABASE_CONNECT_TIMEOUT,
    )
    DATABASE_ACQUIRE_TIMEOUT: float = _parse_positive_float(
        os.environ.get("DATABASE_ACQUIRE_TIMEOUT", ""),
        _DEFAULT_DATABASE_ACQUIRE_TIMEOUT,
    )
    DATABASE_STATEMENT_TIMEOUT_MS: int = _parse_positive_int(
        os.environ.get("DATABASE_STATEMENT_TIMEOUT_MS", ""),
        _DEFAULT_DATABASE_STATEMENT_TIMEOUT_MS,
    )
    # Valida TLS al importar el módulo.
    _validate_postgres_tls(DATABASE_URL)
    # Spec 020 (RF-5, RF-6, RNF-2, RNF-5, RNF-6, RNF-9, CL-1): access
    # thresholds and secrets. Invalid values fail the load explicitly.
    APP_ENV: str = os.environ.get("APP_ENV", "").strip().lower()
    SESSION_IDLE_SECONDS: int = _parse_required_positive_int(
        "SESSION_IDLE_SECONDS",
        _DEFAULT_SESSION_IDLE_SECONDS,
    )
    SESSION_ABSOLUTE_SECONDS: int = _parse_required_positive_int(
        "SESSION_ABSOLUTE_SECONDS",
        _DEFAULT_SESSION_ABSOLUTE_SECONDS,
    )
    if SESSION_ABSOLUTE_SECONDS <= SESSION_IDLE_SECONDS:
        raise ValueError(
            "SESSION_ABSOLUTE_SECONDS debe ser mayor que "
            "SESSION_IDLE_SECONDS."
        )
    LOGIN_MAX_ATTEMPTS: int = _parse_required_positive_int(
        "LOGIN_MAX_ATTEMPTS",
        _DEFAULT_LOGIN_MAX_ATTEMPTS,
    )
    LOGIN_WINDOW_SECONDS: int = _parse_required_positive_int(
        "LOGIN_WINDOW_SECONDS",
        _DEFAULT_LOGIN_WINDOW_SECONDS,
    )
    SESSION_COOKIE_SECURE: bool = _parse_required_bool(
        "SESSION_COOKIE_SECURE",
        True,
    )
    AUDIT_RETENTION_DAYS: int = _parse_required_positive_int(
        "AUDIT_RETENTION_DAYS",
        _DEFAULT_AUDIT_RETENTION_DAYS,
    )
    # Secrets come only from the environment; no value is embedded here.
    SECRET_KEY: str = os.environ.get("SECRET_KEY", "")
    CSRF_SECRET: str = os.environ.get("CSRF_SECRET", "")
    if APP_ENV == "production" and not SESSION_COOKIE_SECURE:
        raise RuntimeError(
            "APP_ENV=production exige SESSION_COOKIE_SECURE=true."
        )
    if APP_ENV == "production" and not CSRF_SECRET.strip() and not (
        SECRET_KEY.strip()
    ):
        raise RuntimeError(
            "APP_ENV=production exige CSRF_SECRET o SECRET_KEY."
        )
    SITE_NAME: str = "Carolina Gómez"
    TESTING: bool = False
    DEBUG: bool = False
    # HU-007: n8n automation; empty URL = automation disabled (RF-2)
    AUTOMATION_WEBHOOK_URL: str = os.environ.get("AUTOMATION_WEBHOOK_URL", "")
    AUTOMATION_TIMEOUT_SECONDS: float = _parse_timeout_seconds(
        os.environ.get("AUTOMATION_TIMEOUT_SECONDS", "")
    )
    # HU-007 enmienda 2 (Q7/D14): optional auth header "Name: value"; empty = none.
    # The token is an environment secret: never commit it to the repository.
    AUTOMATION_WEBHOOK_AUTH_HEADER: str = os.environ.get(
        "AUTOMATION_WEBHOOK_AUTH_HEADER", ""
    )
    # HU-018 (spec 018, D9): admin token only by environment variable; empty
    # disables the admin surface. Never commit a real token to the repository.
    CONSULTORIO_ADMIN_TOKEN: str = os.environ.get(
        "CONSULTORIO_ADMIN_TOKEN", ""
    )


class TestConfig(Config):
    TESTING: bool = True
    DEBUG: bool = False
    # Local tests run over HTTP, so the Secure attribute would drop the
    # cookie. This fixed value is clearly non-production and never a secret.
    SESSION_COOKIE_SECURE: bool = False
    CSRF_SECRET: str = "test-csrf-secret-not-for-production"
