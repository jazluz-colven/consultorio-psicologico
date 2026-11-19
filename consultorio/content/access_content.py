"""Access literals for HU-020 (spec 020).

Contractual copy from the «Textos contractuales aprobados (2026-11-18)»
section of spec 020 (base table Q-13 plus the complementary table). Mirrored
in tests/expected_content.py (changing copy requires a spec PR first).
No logic, no imports, no database access.
"""

# Base table (Q-13): 9 contractual literals (spec 020)
ACCESS_PAGE_TITLE: str = "Acceso al consultorio"
ACCESS_LABEL_USERNAME: str = "Usuario"
ACCESS_LABEL_PASSWORD: str = "Contraseña"
ACCESS_LOGIN_BUTTON: str = "Iniciar sesión"
ACCESS_LOGOUT_BUTTON: str = "Cerrar sesión"
ACCESS_INVALID_CREDENTIALS: str = "Usuario o contraseña incorrectos."
ACCESS_SESSION_EXPIRED: str = "Tu sesión expiró. Inicia sesión de nuevo."
ACCESS_ACCOUNT_LOCKED: str = "Demasiados intentos. Inténtalo de nuevo más tarde."
ACCESS_DENIED: str = "No tienes acceso a esta sección."

# Complementary table (2026-11-18 ajustes): 11 contractual literals (spec 020)
ACCESS_PASSWORD_CHANGE_TITLE: str = "Cambio obligatorio de contraseña"
ACCESS_PASSWORD_CHANGE_NOTICE: str = (
    "Por seguridad, debes cambiar la contraseña inicial antes de continuar."
)
ACCESS_LABEL_CURRENT_PASSWORD: str = "Contraseña actual"
ACCESS_LABEL_NEW_PASSWORD: str = "Nueva contraseña"
ACCESS_LABEL_REPEAT_PASSWORD: str = "Repite la nueva contraseña"
ACCESS_PASSWORD_CHANGE_BUTTON: str = "Cambiar contraseña"
ACCESS_PASSWORD_MISMATCH: str = "Las contraseñas no coinciden."
ACCESS_PASSWORD_SAME_AS_INITIAL: str = (
    "La nueva contraseña debe ser distinta de la inicial."
)
ACCESS_PASSWORD_TOO_SHORT: str = (
    "La nueva contraseña debe tener al menos 12 caracteres."
)
ACCESS_PASSWORD_SAME_AS_USERNAME: str = (
    "La nueva contraseña no puede ser igual al usuario."
)
ACCESS_OPERATION_FAILED: str = (
    "No pudimos completar la operación. Inténtalo de nuevo."
)
