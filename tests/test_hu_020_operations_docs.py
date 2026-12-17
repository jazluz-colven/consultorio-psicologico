"""T21/T22 operations-documentation tests (Spec 020, TC-020-039 part).

T21 covers the audit/retention document; T22 covers the access/provisioning
document and the production cutover runbook. The documentation is a contract:
it must describe both scripts, the retention values, the backup requirement, the
two accounts, the secure cutover and the read-only nature of the queries, and it
must not contain real secrets or a full DSN with credentials.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OPS_DOC = ROOT / "docs" / "operaciones" / "auditoria-020.md"
EVIDENCE_DOC = (
    ROOT / "docs" / "evidencias" / "hu-020" / "t21-retencion-consulta-mantenimiento.md"
)
ACCESS_DOC = ROOT / "docs" / "operaciones" / "acceso-020.md"
POSTGRES_DOC = ROOT / "docs" / "operaciones" / "postgresql.md"
T22_EVIDENCE = (
    ROOT / "docs" / "evidencias" / "hu-020" / "t22-documentacion-operativa-runbook.md"
)


def _text() -> str:
    assert OPS_DOC.is_file(), f"Falta {OPS_DOC}"
    return OPS_DOC.read_text(encoding="utf-8")


def _access_text() -> str:
    assert ACCESS_DOC.is_file(), f"Falta {ACCESS_DOC}"
    return ACCESS_DOC.read_text(encoding="utf-8")


def _postgres_text() -> str:
    assert POSTGRES_DOC.is_file(), f"Falta {POSTGRES_DOC}"
    return POSTGRES_DOC.read_text(encoding="utf-8")


def test_document_exists_and_has_traceability():
    text = _text()
    assert "Spec 020" in text
    assert "plan.md" in text
    assert "T21" in text


def test_document_describes_retention_values():
    text = _text()
    assert "365" in text
    assert "30" in text
    assert "1 día" in text
    assert "audit_log" in text
    assert "login_attempts" in text
    assert "sessions" in text


def test_document_documents_both_scripts_and_their_flags():
    text = _text()
    for token in (
        "scripts.audit_maintenance",
        "scripts.audit_query",
        "--dry-run",
        "--confirm-backup",
        "--retention-days",
        "--batch-size",
        "--from",
        "--to",
        "--actor",
        "--action",
        "--result",
        "--limit",
    ):
        assert token in text, f"Falta {token!r} en {OPS_DOC.name}"


def test_document_states_backup_and_read_only_guarantees():
    text = _text()
    assert "copia de seguridad" in text
    assert "solo lectura" in text
    assert "no ejecuta ningún `DELETE`" in text or "no ejecuta ningún DELETE" in text
    assert "No hay ruta web" in text


def test_document_does_not_contain_secrets_or_a_credentialled_dsn():
    text = _text()
    assert not re.search(r"postgres(?:ql)?://[^\s]*:[^\s]*@", text)
    for forbidden in (
        "POSTGRES_PASSWORD=",
        "SECRET_KEY=",
        "hash-not-a-real-password",
        "csrf-",
    ):
        assert forbidden not in text


def test_evidence_file_will_document_real_results():
    # The evidence is written after the final suite run; when present it must
    # record the focus counts and the full-suite result without secrets.
    if not EVIDENCE_DOC.is_file():
        return
    text = EVIDENCE_DOC.read_text(encoding="utf-8")
    assert "T21" in text
    assert "pytest" in text
    assert "PASS" in text
    assert not re.search(r"postgres(?:ql)?://[^\s]*:[^\s]*@", text)


# --- T22: operational access document and production cutover runbook ---------


def test_access_document_exists_and_has_traceability():
    text = _access_text()
    for token in (
        "Spec 020",
        "plan.md",
        "T22",
        "RF-20",
        "RNF-7",
        "RNF-11",
        "D10",
        "D17",
    ):
        assert token in text, f"Falta {token!r} en {ACCESS_DOC.name}"


def test_access_document_describes_two_accounts_and_the_services():
    text = _access_text()
    for token in (
        "admin",
        "administrator",
        "psicologa",
        "psychologist",
        "provision_account",
        "reset_password",
        "access_service.provision_account(username, role, temporary_password, database)",
        "access_service.reset_password(username, temporary_password, database)",
        "<TEMPORAL_ADMIN>",
        "<TEMPORAL_PSICOLOGA>",
    ):
        assert token in text, f"Falta {token!r} en {ACCESS_DOC.name}"


def test_access_document_uses_console_here_string_with_getpass():
    text = _access_text()
    assert "py -3.14 -" in text
    assert "@'" in text
    assert "getpass" in text
    assert "DatabaseTarget.from_config(Config)" in text
    assert "Database(target)" in text


def test_access_document_requires_secure_channel_and_no_secret_storage():
    lowered = re.sub(r"\s+", " ", _access_text().lower())
    assert "canal seguro" in lowered
    assert "fuera del repositorio" in lowered
    for token in ("prohibido", "documentar", "loguear", "commitear"):
        assert token in lowered, f"Falta {token!r} en {ACCESS_DOC.name}"


def test_access_document_describes_password_policy_and_reset():
    text = _access_text()
    assert "12" in text
    assert "must_change_password" in text
    assert "revoca todas las sesiones" in text
    assert "primer acceso" in text
    assert "tras un reset" in text


def test_access_document_has_five_step_runbook_in_order():
    text = _access_text()
    anchors = [
        "### Paso 1 — Migraciones",
        "### Paso 2 — Aprovisionar",
        "### Paso 3 — Desplegar",
        "### Paso 4 — Verificar",
        "### Paso 5 — Retirar",
    ]
    positions = [text.index(anchor) for anchor in anchors]
    assert positions == sorted(positions), "Los cinco pasos no están en orden"
    assert len(set(positions)) == 5


def test_access_document_declares_blocking_rule_and_token_retirement():
    text = _access_text()
    lowered = re.sub(r"\s+", " ", text.lower())
    assert "regla bloqueante" in lowered
    assert "no se despliega" in lowered
    assert "sin las cuentas provisionadas" in lowered
    assert "CONSULTORIO_ADMIN_TOKEN" in text
    assert "retirar" in lowered
    assert "no se recrea" in lowered


def test_access_document_verifies_old_token_paths_no_longer_authorize():
    text = _access_text()
    for token in ("?token=", "X-Admin-Token", "admin_token"):
        assert token in text, f"Falta {token!r} en {ACCESS_DOC.name}"


def test_access_document_does_not_contain_secrets_or_a_credentialled_dsn():
    text = _access_text()
    assert not re.search(r"postgres(?:ql)?://[^\s]*:[^\s]*@", text)
    assert not re.search(
        r"scrypt\$n=\d+,r=\d+,p=\d+\$[A-Za-z0-9+/=]+\$[A-Za-z0-9+/=]+", text
    )
    assert not re.search(r"Bearer\s+[A-Za-z0-9._-]{10,}", text)
    for forbidden in (
        "POSTGRES_PASSWORD=",
        "SECRET_KEY=",
        "hash-not-a-real-password",
        "csrf-",
    ):
        assert forbidden not in text


def test_access_document_documents_readonly_verification_and_audit_link():
    text = _access_text()
    assert "solo lectura" in text
    assert "auditoria-020.md" in text
    assert "schema_migrations" in text
    assert "SELECT username, role, must_change_password" in text


def test_postgresql_document_lists_access_tables_and_migrations():
    text = _postgres_text()
    for table in ("users", "sessions", "login_attempts", "audit_log"):
        assert table in text, f"Falta {table!r} en {POSTGRES_DOC.name}"
    assert "1..9" in text
    assert "PG_SCHEMA_STEPS" in text


def test_postgresql_document_retires_shared_token_variable():
    text = _postgres_text()
    assert "CONSULTORIO_ADMIN_TOKEN" not in text
    assert "acceso-020.md" in text


def test_access_document_denies_other_internal_functions_until_password_change():
    text = _access_text()
    lowered = re.sub(r"\s+", " ", text.lower())
    assert "cualquier otra función del área interna se deniega sin efectos" in lowered
    assert "must_change_password" in text
    assert "rf-20" in lowered


def test_access_document_limits_procedure_to_exactly_two_accounts():
    text = _access_text()
    lowered = re.sub(r"\s+", " ", text.lower())
    plain = re.sub(r"[*`]", "", lowered)
    assert "exactamente dos cuentas" in plain
    assert "no se crean más cuentas" in plain


def test_access_document_rollback_restores_admin_token_from_secret_manager():
    text = _access_text()
    lowered = re.sub(r"\s+", " ", text.lower())
    assert "rollback" in lowered
    assert "paso 5" in lowered
    assert "CONSULTORIO_ADMIN_TOKEN" in text
    assert "gestor de secretos" in lowered
    assert "restaurar la variable desde el gestor de secretos" in lowered


def test_access_document_step_one_includes_ensure_schema_command():
    text = _access_text()
    step_one = text.split("### Paso 1", 1)[1].split("### Paso 2", 1)[0]
    assert "ensure_schema()" in step_one
    assert "Database(DatabaseTarget.from_config(Config)).ensure_schema()" in step_one
    assert "1..9" in step_one
    assert "idempotente" in step_one


def test_postgresql_document_lists_migrations_five_to_nine_rows():
    text = _postgres_text()
    expected = {
        5: "users",
        6: "sessions",
        7: "login_attempts",
        8: "audit_log",
        9: "audit_log_occurred_idx",
    }
    for version, token in expected.items():
        pattern = rf"^\|\s*{version}\s*\|.*{re.escape(token)}"
        assert re.search(pattern, text, re.MULTILINE), (
            f"Falta la fila de migración {version} con {token!r} en "
            f"{POSTGRES_DOC.name}"
        )


def test_t22_evidence_file_documents_real_results_without_secrets():
    if not T22_EVIDENCE.is_file():
        return
    text = T22_EVIDENCE.read_text(encoding="utf-8")
    assert "T22" in text
    assert "pytest" in text
    assert "PASS" in text
    assert not re.search(r"postgres(?:ql)?://[^\s]*:[^\s]*@", text)
    assert not re.search(
        r"scrypt\$n=\d+,r=\d+,p=\d+\$[A-Za-z0-9+/=]+\$[A-Za-z0-9+/=]+", text
    )
