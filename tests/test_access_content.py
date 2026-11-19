"""Mirror tests for HU-020 access content (spec 020, TC-020-002).

The 20 contractual literals of «Textos contractuales aprobados (2026-11-18)»
(base table Q-13 plus complementary table) must be identical in
``consultorio.content.access_content`` and ``tests.expected_content``, and
match the spec character by character. ``access_content`` must contain no
logic and no imports (no external dependencies).
"""

import ast
from pathlib import Path

from consultorio.content import access_content

from tests import expected_content as expected

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ACCESS_CONTENT_PATH = (
    PROJECT_ROOT / "consultorio" / "content" / "access_content.py"
)

# Trazabilidad: «Textos contractuales aprobados (2026-11-18)» de la spec 020.
# Literales hardcodeados a propósito: el test no lee el Markdown en tiempo de
# ejecución.
CONTRACTUAL_LITERALS = {
    # Tabla base (Q-13)
    "ACCESS_PAGE_TITLE": "Acceso al consultorio",
    "ACCESS_LABEL_USERNAME": "Usuario",
    "ACCESS_LABEL_PASSWORD": "Contraseña",
    "ACCESS_LOGIN_BUTTON": "Iniciar sesión",
    "ACCESS_LOGOUT_BUTTON": "Cerrar sesión",
    "ACCESS_INVALID_CREDENTIALS": "Usuario o contraseña incorrectos.",
    "ACCESS_SESSION_EXPIRED": "Tu sesión expiró. Inicia sesión de nuevo.",
    "ACCESS_ACCOUNT_LOCKED": "Demasiados intentos. Inténtalo de nuevo más tarde.",
    "ACCESS_DENIED": "No tienes acceso a esta sección.",
    # Tabla complementaria (ajustes 2026-11-18)
    "ACCESS_PASSWORD_CHANGE_TITLE": "Cambio obligatorio de contraseña",
    "ACCESS_PASSWORD_CHANGE_NOTICE": (
        "Por seguridad, debes cambiar la contraseña inicial antes de continuar."
    ),
    "ACCESS_LABEL_CURRENT_PASSWORD": "Contraseña actual",
    "ACCESS_LABEL_NEW_PASSWORD": "Nueva contraseña",
    "ACCESS_LABEL_REPEAT_PASSWORD": "Repite la nueva contraseña",
    "ACCESS_PASSWORD_CHANGE_BUTTON": "Cambiar contraseña",
    "ACCESS_PASSWORD_MISMATCH": "Las contraseñas no coinciden.",
    "ACCESS_PASSWORD_SAME_AS_INITIAL": (
        "La nueva contraseña debe ser distinta de la inicial."
    ),
    "ACCESS_PASSWORD_TOO_SHORT": (
        "La nueva contraseña debe tener al menos 12 caracteres."
    ),
    "ACCESS_PASSWORD_SAME_AS_USERNAME": (
        "La nueva contraseña no puede ser igual al usuario."
    ),
    "ACCESS_OPERATION_FAILED": (
        "No pudimos completar la operación. Inténtalo de nuevo."
    ),
}


def test_tc_020_002_literales_acceso_coinciden_con_spec_y_espejo() -> None:
    # Exactly the 20 contractual literals, no more and no less.
    assert len(CONTRACTUAL_LITERALS) == 20

    # module == mirror == spec, character by character.
    for name, spec_text in CONTRACTUAL_LITERALS.items():
        assert getattr(access_content, name) == spec_text, name
        assert getattr(expected, name) == spec_text, name

    # Exactly the 20 ACCESS_ constants exported, no surpluses or omissions.
    exported = {
        name for name in vars(access_content) if name.startswith("ACCESS_")
    }
    assert exported == set(CONTRACTUAL_LITERALS)

    # The mirror keeps every value distinct (no accidental reuse of an existing
    # literal) and no ACCESS_ constant was left out of expected_content.
    assert len(set(CONTRACTUAL_LITERALS.values())) == 20
    for name in exported:
        assert hasattr(expected, name), name


def test_tc_020_002_sin_logica_ni_dependencias_externas() -> None:
    tree = ast.parse(ACCESS_CONTENT_PATH.read_text(encoding="utf-8"))

    # No imports at all: only stdlib/consultorio would be allowed, and this
    # module needs none.
    imported_roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            assert node.module is not None
            imported_roots.add(node.module.split(".")[0])

    assert imported_roots == set(), "access_content must not import anything"

    # No logic: every top-level statement is the docstring or an assignment.
    is_docstring = (
        lambda node: isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    )
    for index, node in enumerate(tree.body):
        if index == 0 and is_docstring(node):
            continue
        assert isinstance(node, (ast.Assign, ast.AnnAssign)), ast.dump(node)

    # No function/class definitions and no calls anywhere in the module.
    assert not any(
        isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        for node in ast.walk(tree)
    )
    assert not any(isinstance(node, ast.Call) for node in ast.walk(tree))
