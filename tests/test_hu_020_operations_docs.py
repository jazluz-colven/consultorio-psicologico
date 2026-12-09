"""T21 operations-documentation tests (Spec 020, TC-020-039 part).

The documentation is a contract: it must describe both scripts, the retention
values, the backup requirement and the read-only nature of the query, and it
must not contain real secrets or a full DSN with credentials.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OPS_DOC = ROOT / "docs" / "operaciones" / "auditoria-020.md"
EVIDENCE_DOC = (
    ROOT / "docs" / "evidencias" / "hu-020" / "t21-retencion-consulta-mantenimiento.md"
)


def _text() -> str:
    assert OPS_DOC.is_file(), f"Falta {OPS_DOC}"
    return OPS_DOC.read_text(encoding="utf-8")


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
