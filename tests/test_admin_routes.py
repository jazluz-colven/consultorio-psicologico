"""Spec 018 admin routes protected by Spec 020 session/role/CSRF (T18).

Covers the adapted Spec 018 scenarios (detail with its mandatory summary and
both forms, missing reference, delegated cancellation, reschedule, double POST
and the RF-7 submit guard) plus TC-020-025..028:

* anonymous requests are ``401`` with ``ACCESS_SESSION_EXPIRED`` and a safe
  ``/acceso`` link; ``must_change_password`` redirects ``GET`` and rejects
  ``POST``; both internal roles get ``200``;
* the detail is reachable with a real session, both forms carry the session
  ``csrf_token`` and no ``admin_token`` exists anywhere; the old ``?token=`` and
  ``X-Admin-Token`` do not authorize without a session nor replace CSRF;
* cancellation keeps the 010/018 literals and rules, and a missing/foreign CSRF
  is a ``403`` with an ``access_denied/denied`` ``csrf_invalid`` audit row and no
  cancellation;
* reschedule keeps the 018 rules (patient copy, new appointment, previous
  cancellation, conflict).

Everything runs against the real PostgreSQL schema from ``pg_target``: no
database mocks. Only the pre-existing ``automation_service``/``admin`` service
mocks used by the 018 suite are kept, and they never replace persistence.
"""

import logging
import re
from datetime import date, timedelta
from unittest import mock

import pytest

from consultorio import DATABASE_EXTENSION_KEY
from consultorio.config import Config
from consultorio.content import access_content
from consultorio.content import admin_content as ac
from consultorio.content.appointment_content import (
    BOOKING_HOURS,
    MSG_PERSISTENCE_UNAVAILABLE,
    STATUS_CANCELLED,
    STATUS_CANCELLED_LABEL,
    STATUS_CONFIRMED_LABEL,
)
from consultorio.content.services_catalog import SERVICES_CATALOG
from consultorio.errors import PersistenceUnavailable
from consultorio.persistence import access_repository
from consultorio.persistence import appointments_repository as repository
from consultorio.persistence.appointments_repository import Appointment
from consultorio.services import audit_service, automation_service, session_service
from consultorio.services.appointment_service import SLOT_TAKEN
from consultorio.services.email_service import format_spanish_date
from consultorio.services.session_service import SESSION_COOKIE_NAME
from consultorio.web import admin as admin_module

SERVICE_KEY = "nutrition"
SERVICE_NAME = str(SERVICES_CATALOG[SERVICE_KEY]["name"])
DOCUMENT_NUMBER = "1234567890"
PATIENT_NAME = "Paciente de prueba"
PATIENT_EMAIL = "paciente@ejemplo.test"
PATIENT_PHONE = "3001234567"
MISSING_ID = 999999
ADMIN_JS = Config.STATIC_DIR / "js" / "admin.js"


def _future_weekday() -> str:
    candidate = date.today()
    while candidate.weekday() >= 5:
        candidate += timedelta(days=1)
    return candidate.isoformat()


def _database(app):
    return app.extensions[DATABASE_EXTENSION_KEY]


def _make_account(
    app,
    username: str = "psicologa",
    role: str = "psychologist",
    *,
    must_change_password: bool = False,
):
    return access_repository.insert_account(
        username,
        role,
        "hash-not-a-real-password",
        _database(app),
        must_change_password=must_change_password,
    )


def _make_session(app, account):
    return session_service.create(
        account, _database(app), absolute_seconds=28800
    )


def _authorize(client, created) -> None:
    client.set_cookie(SESSION_COOKIE_NAME, created.token)


def _insert_appointment(app, slot: str = "09:00") -> Appointment:
    data = {
        "document_type": "CC",
        "document_number": DOCUMENT_NUMBER,
        "patient_name": PATIENT_NAME,
        "email": PATIENT_EMAIL,
        "phone": PATIENT_PHONE,
        "service": SERVICE_KEY,
        "date": _future_weekday(),
        "time": slot,
    }
    return repository.insert_appointment(data, _database(app))


def _appointment_count(app) -> int:
    with _database(app).connection() as connection:
        row = connection.execute(
            "SELECT COUNT(*) AS total FROM appointments"
        ).fetchone()
    return int(row["total"])


def _event_counts(app) -> dict[str, int]:
    """Rows per ``event_type``; avoids counting unrelated events blindly."""
    with _database(app).connection() as connection:
        rows = connection.execute(
            "SELECT event_type, COUNT(*) AS total FROM automation_events"
            " GROUP BY event_type"
        ).fetchall()
    return {row["event_type"]: int(row["total"]) for row in rows}


def _reschedule_data(
    csrf_token: str,
    booking_date: str | None = None,
    slot: str = "10:00",
    service: str = SERVICE_KEY,
) -> dict[str, str]:
    return {
        "csrf_token": csrf_token,
        "service": service,
        "date": booking_date or _future_weekday(),
        "time": slot,
    }


def _audit_rows(app) -> list:
    return audit_service.query(_database(app), limit=1000)


def _assert_headers(response) -> None:
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Referrer-Policy"] == "no-referrer"


def _assert_denied(
    response,
    *,
    status: int,
    message: str,
    forbidden: tuple[str, ...],
) -> None:
    assert response.status_code == status
    html = response.get_data(as_text=True)
    assert message in html
    assert "/acceso" in html
    _assert_headers(response)
    for value in forbidden:
        assert value not in html, value


def _assert_denial_audit(app, *, reason: str, account) -> None:
    rows = _audit_rows(app)
    assert len(rows) == 1
    entry = rows[0]
    assert entry.action == "access_denied"
    assert entry.result == "denied"
    assert entry.reason == reason
    assert entry.actor_username == account.username
    assert entry.actor_account_id == account.id


def _assert_latest_denial_audit(app, *, reason: str, account) -> None:
    """Check the newest denial row when several denials share one test.

    ``audit_service.query`` returns newest first (``occurred_at DESC, id DESC``),
    so ``rows[0]`` is the row just written by the guard.
    """
    rows = _audit_rows(app)
    assert rows, "expected at least one audit row"
    entry = rows[0]
    assert entry.action == "access_denied"
    assert entry.result == "denied"
    assert entry.reason == reason
    assert entry.actor_username == account.username
    assert entry.actor_account_id == account.id


@pytest.fixture()
def admin_app(app):
    app.config.update(
        AUTOMATION_WEBHOOK_URL="",
        AUTOMATION_WEBHOOK_AUTH_HEADER="",
    )
    return app


@pytest.fixture()
def admin_client(admin_app):
    return admin_app.test_client()


# ---------------------------------------------------------------------------
# Adapted Spec 018 coverage (now with a real session and CSRF)
# ---------------------------------------------------------------------------


def test_tc_018_002_get_detalle_con_sesion_resumen_formularios_y_cancelada(
    admin_app, admin_client
) -> None:
    account = _make_account(admin_app)
    created_session = _make_session(admin_app, account)
    _authorize(admin_client, created_session)

    created = _insert_appointment(admin_app)
    path = f"/admin/citas/{created.id}"

    response = admin_client.get(path)
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    # Mandatory summary (RF-2).
    assert PATIENT_NAME in html
    assert SERVICE_NAME in html
    assert format_spanish_date(created.date) in html
    assert created.time in html
    assert STATUS_CONFIRMED_LABEL in html
    assert ac.ADMIN_LABEL_PATIENT in html
    assert ac.ADMIN_LABEL_SUMMARY in html

    # Both forms with their contractual copy and the session CSRF field.
    assert "admin__cancel-form" in html
    assert "admin__reschedule-form" in html
    assert ac.ADMIN_CANCEL_NOTICE in html
    assert ac.ADMIN_CANCEL_BUTTON in html
    assert ac.ADMIN_RESCHEDULE_NOTICE in html
    assert ac.ADMIN_RESCHEDULE_BUTTON in html

    csrf_inputs = re.findall(
        r'<input(?=[^>]*\btype="hidden")'
        r'(?=[^>]*\bname="csrf_token")[^>]*>',
        html,
    )
    assert len(csrf_inputs) == 2
    for csrf_input in csrf_inputs:
        assert f'value="{created_session.session.csrf_token}"' in csrf_input
    assert "admin_token" not in html

    # RF-19: a safe way back to the internal landing.
    assert 'href="/interno"' in html
    assert ac.ADMIN_BACK_BUTTON in html

    # The reschedule form is fed by the real catalog and the 14 hours.
    for item in SERVICES_CATALOG.values():
        assert str(item["name"]) in html
    for hour in BOOKING_HOURS:
        assert f'value="{hour}"' in html

    date_input = re.search(r'<input[^>]*\btype="date"[^>]*>', html)
    assert date_input is not None
    assert 'name="date"' in date_input.group(0)

    _assert_headers(response)

    # A cancelled appointment keeps the summary but loses the operative forms.
    repository.update_appointment_status(
        created.id, STATUS_CANCELLED, _database(admin_app)
    )
    cancelled = admin_client.get(path)
    assert cancelled.status_code == 200
    html = cancelled.get_data(as_text=True)
    assert STATUS_CANCELLED_LABEL in html
    assert STATUS_CONFIRMED_LABEL not in html
    assert "admin__form" not in html
    assert ac.ADMIN_CANCEL_BUTTON not in html
    assert ac.ADMIN_RESCHEDULE_BUTTON not in html


def test_tc_018_003_cita_inexistente_404(admin_app, admin_client) -> None:
    account = _make_account(admin_app)
    created_session = _make_session(admin_app, account)
    _authorize(admin_client, created_session)

    responses = (
        admin_client.get(f"/admin/citas/{MISSING_ID}"),
        admin_client.post(
            f"/admin/citas/{MISSING_ID}/cancelar",
            data={"csrf_token": created_session.session.csrf_token},
        ),
    )

    for response in responses:
        assert response.status_code == 404
        html = response.get_data(as_text=True)
        assert ac.ADMIN_APPOINTMENT_NOT_FOUND in html
        assert access_content.ACCESS_DENIED not in html
        _assert_headers(response)


def test_tc_018_004_post_cancelar_con_sesion(admin_app, admin_client) -> None:
    account = _make_account(admin_app)
    created_session = _make_session(admin_app, account)
    _authorize(admin_client, created_session)

    first = _insert_appointment(admin_app, "08:00")
    second = _insert_appointment(admin_app, "08:30")

    for appointment in (first, second):
        response = admin_client.post(
            f"/admin/citas/{appointment.id}/cancelar",
            data={"csrf_token": created_session.session.csrf_token},
        )
        assert response.status_code == 200
        html = response.get_data(as_text=True)
        assert ac.ADMIN_CANCEL_SUCCESS in html
        assert ac.ADMIN_MSG_ALREADY_CANCELLED not in html
        # RF-19: the result page also links back to the safe internal landing.
        assert 'href="/interno"' in html
        assert ac.ADMIN_BACK_BUTTON in html
        _assert_headers(response)

        current = repository.get_appointment_by_id(
            appointment.id, _database(admin_app)
        )
        assert current is not None
        assert current.status == STATUS_CANCELLED

    # Re-posting a cancelled appointment is a safe conflict, not a new cancel.
    repeat = admin_client.post(
        f"/admin/citas/{first.id}/cancelar",
        data={"csrf_token": created_session.session.csrf_token},
    )
    assert repeat.status_code == 200
    repeat_html = repeat.get_data(as_text=True)
    assert ac.ADMIN_MSG_ALREADY_CANCELLED in repeat_html
    assert ac.ADMIN_CANCEL_SUCCESS not in repeat_html


def test_tc_018_013_guard_rf_7_en_html_y_admin_js(
    admin_app, admin_client
) -> None:
    account = _make_account(admin_app)
    created_session = _make_session(admin_app, account)
    _authorize(admin_client, created_session)

    created = _insert_appointment(admin_app)
    response = admin_client.get(f"/admin/citas/{created.id}")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    assert re.search(r'<script[^>]+src="[^"]*js/admin\.js"', html) is not None

    for form_class in ("admin__cancel-form", "admin__reschedule-form"):
        form = re.search(
            rf'<form[^>]*class="[^"]*{form_class}[^"]*"[^>]*>', html
        )
        assert form is not None
        assert "admin__form" in form.group(0)

    buttons = re.findall(
        r'<button[^>]*class="[^"]*admin__submit[^"]*"[^>]*>', html
    )
    assert len(buttons) == 2
    for button in buttons:
        assert "disabled" not in button
        assert "aria-busy" not in button

    js = ADMIN_JS.read_text(encoding="utf-8")
    assert 'querySelectorAll(".admin__form")' in js
    assert re.search(
        r'if\s*\(\s*submitting\s*\)\s*\{[^}]*event\.preventDefault\(\)',
        js,
        re.S,
    )
    assert "button.disabled = true" in js
    assert 'form.setAttribute("aria-busy", "true")' in js
    assert "initAdminForms" in js
    assert "import " not in js
    assert "import(" not in js
    assert "require(" not in js
    # CSRF travels in the form field; the browser never generates or stores it.
    assert "localStorage" not in js
    assert "sessionStorage" not in js
    assert "fetch(" not in js
    assert "document.write" not in js


def test_tc_018_006_cancelar_inexistente_ya_cancelada_y_reprogramar_cancelada(
    admin_app, admin_client
) -> None:
    account = _make_account(admin_app)
    created_session = _make_session(admin_app, account)
    _authorize(admin_client, created_session)
    csrf_token = created_session.session.csrf_token

    missing = admin_client.post(
        f"/admin/citas/{MISSING_ID}/cancelar",
        data={"csrf_token": csrf_token},
    )
    assert missing.status_code == 404
    assert ac.ADMIN_APPOINTMENT_NOT_FOUND in missing.get_data(as_text=True)

    created = _insert_appointment(admin_app)
    first_cancel = admin_client.post(
        f"/admin/citas/{created.id}/cancelar", data={"csrf_token": csrf_token}
    )
    assert first_cancel.status_code == 200
    assert ac.ADMIN_CANCEL_SUCCESS in first_cancel.get_data(as_text=True)

    appointments_after_cancel = _appointment_count(admin_app)
    events_after_cancel = _event_counts(admin_app)

    repeat_cancel = admin_client.post(
        f"/admin/citas/{created.id}/cancelar", data={"csrf_token": csrf_token}
    )
    assert repeat_cancel.status_code == 200
    assert ac.ADMIN_MSG_ALREADY_CANCELLED in repeat_cancel.get_data(as_text=True)
    current = repository.get_appointment_by_id(
        created.id, _database(admin_app)
    )
    assert current is not None and current.status == STATUS_CANCELLED
    assert _appointment_count(admin_app) == appointments_after_cancel
    assert _event_counts(admin_app) == events_after_cancel

    # Already cancelled: invalid reschedule data must not even be validated.
    with (
        mock.patch.object(admin_module, "validate_booking") as validate,
        mock.patch.object(admin_module, "cancel_appointment") as cancel,
        mock.patch.object(admin_module, "create_booking") as create,
    ):
        rescheduled = admin_client.post(
            f"/admin/citas/{created.id}/reprogramar",
            data={"csrf_token": csrf_token, "service": "", "date": "", "time": ""},
        )
    validate.assert_not_called()
    cancel.assert_not_called()
    create.assert_not_called()
    assert rescheduled.status_code == 200
    assert ac.ADMIN_MSG_ALREADY_CANCELLED in rescheduled.get_data(as_text=True)
    current = repository.get_appointment_by_id(
        created.id, _database(admin_app)
    )
    assert current is not None and current.status == STATUS_CANCELLED
    assert _appointment_count(admin_app) == appointments_after_cancel
    assert _event_counts(admin_app) == events_after_cancel


def test_tc_018_008_reprogramacion_exitosa_copia_paciente_y_usa_id_real(
    admin_app, admin_client
) -> None:
    account = _make_account(admin_app)
    created_session = _make_session(admin_app, account)
    _authorize(admin_client, created_session)

    created = _insert_appointment(admin_app, "09:00")
    new_date = _future_weekday()
    new_service = "psychology_integral"

    with mock.patch.object(
        automation_service, "_post_webhook", return_value=200
    ) as post:
        response = admin_client.post(
            f"/admin/citas/{created.id}/reprogramar",
            data=_reschedule_data(
                created_session.session.csrf_token,
                booking_date=new_date,
                slot="10:00",
                service=new_service,
            ),
        )
    # The test automation URL is empty: no real HTTP request is attempted.
    post.assert_not_called()
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    match = re.search(r"Cita reprogramada\. Nueva cita #(\d+)\.", html)
    assert match is not None
    new_id = int(match.group(1))
    assert ac.ADMIN_RESCHEDULE_SUCCESS_TEMPLATE.format(id=new_id) in html

    old = repository.get_appointment_by_id(created.id, _database(admin_app))
    new = repository.get_appointment_by_id(new_id, _database(admin_app))
    assert old is not None and old.status == STATUS_CANCELLED
    assert new is not None and new.status == "confirmed"
    assert new.id != old.id
    assert new.document_type == created.document_type
    assert new.document_number == created.document_number
    assert new.patient_name == created.patient_name
    assert new.email == created.email
    assert new.phone == created.phone
    assert new.service == new_service
    assert new.date == new_date
    assert new.time == "10:00"


def test_tc_018_012_dos_post_cancelar_y_reprogramar_no_duplican(
    admin_app, admin_client
) -> None:
    account = _make_account(admin_app)
    created_session = _make_session(admin_app, account)
    _authorize(admin_client, created_session)
    csrf_token = created_session.session.csrf_token

    cancelled = _insert_appointment(admin_app, "08:00")
    first_cancel = admin_client.post(
        f"/admin/citas/{cancelled.id}/cancelar", data={"csrf_token": csrf_token}
    )
    assert first_cancel.status_code == 200
    assert ac.ADMIN_CANCEL_SUCCESS in first_cancel.get_data(as_text=True)
    appointments_after_first_cancel = _appointment_count(admin_app)
    events_after_first_cancel = _event_counts(admin_app)

    second_cancel = admin_client.post(
        f"/admin/citas/{cancelled.id}/cancelar", data={"csrf_token": csrf_token}
    )
    assert second_cancel.status_code == 200
    assert ac.ADMIN_MSG_ALREADY_CANCELLED in second_cancel.get_data(as_text=True)
    assert _appointment_count(admin_app) == appointments_after_first_cancel
    assert _event_counts(admin_app) == events_after_first_cancel

    previous = _insert_appointment(admin_app, "08:30")
    payload = _reschedule_data(csrf_token, slot="11:00")
    with mock.patch.object(
        automation_service, "_post_webhook", return_value=200
    ) as post:
        first_reschedule = admin_client.post(
            f"/admin/citas/{previous.id}/reprogramar", data=payload
        )
        assert first_reschedule.status_code == 200
        assert ac.ADMIN_RESCHEDULE_SUCCESS_TEMPLATE.split("{id}")[0] in (
            first_reschedule.get_data(as_text=True)
        )
        appointments_after_first_reschedule = _appointment_count(admin_app)
        events_after_first_reschedule = _event_counts(admin_app)

        second_reschedule = admin_client.post(
            f"/admin/citas/{previous.id}/reprogramar", data=payload
        )
    post.assert_not_called()
    assert second_reschedule.status_code == 200
    assert ac.ADMIN_MSG_ALREADY_CANCELLED in second_reschedule.get_data(
        as_text=True
    )
    assert _appointment_count(admin_app) == appointments_after_first_reschedule
    assert _event_counts(admin_app) == events_after_first_reschedule


def test_tc_018_019_segundo_post_identico_no_duplica_cita_ni_eventos(
    admin_app, admin_client
) -> None:
    account = _make_account(admin_app)
    created_session = _make_session(admin_app, account)
    _authorize(admin_client, created_session)
    csrf_token = created_session.session.csrf_token

    previous = _insert_appointment(admin_app, "09:30")
    payload = _reschedule_data(csrf_token, slot="10:30")

    with mock.patch.object(
        automation_service, "_post_webhook", return_value=200
    ) as post:
        first = admin_client.post(
            f"/admin/citas/{previous.id}/reprogramar", data=payload
        )
        assert first.status_code == 200
        first_html = first.get_data(as_text=True)
        match = re.search(r"Cita reprogramada\. Nueva cita #(\d+)\.", first_html)
        assert match is not None
        new_id = int(match.group(1))

        appointments_after_first = _appointment_count(admin_app)
        events_after_first = _event_counts(admin_app)

        # Refresh/re-POST: the original is cancelled, so the route is a safe
        # conflict that creates nothing and emits no new events (D1).
        second = admin_client.post(
            f"/admin/citas/{previous.id}/reprogramar", data=payload
        )
    post.assert_not_called()
    assert second.status_code == 200
    second_html = second.get_data(as_text=True)
    assert ac.ADMIN_MSG_ALREADY_CANCELLED in second_html
    assert _appointment_count(admin_app) == appointments_after_first
    assert _event_counts(admin_app) == events_after_first

    old = repository.get_appointment_by_id(
        previous.id, _database(admin_app)
    )
    created = repository.get_appointment_by_id(new_id, _database(admin_app))
    assert old is not None and old.status == STATUS_CANCELLED
    assert created is not None and created.status == "confirmed"


# ---------------------------------------------------------------------------
# TC-020-025 — role × route matrix for the 018 surface
# ---------------------------------------------------------------------------


def test_tc_020_025_matriz_rol_y_ruta_018(admin_app, admin_client) -> None:
    created = _insert_appointment(admin_app)
    detail_path = f"/admin/citas/{created.id}"
    cancel_path = f"{detail_path}/cancelar"
    reschedule_path = f"{detail_path}/reprogramar"
    forbidden = (
        PATIENT_NAME,
        PATIENT_EMAIL,
        PATIENT_PHONE,
        DOCUMENT_NUMBER,
        SERVICE_NAME,
        created.time,
        format_spanish_date(created.date),
    )

    # Anonymous: 401 + ACCESS_SESSION_EXPIRED + /acceso, no patient data and no
    # audit row (RF-16 forbids entries without an identifiable actor).
    for method, path in (
        ("get", detail_path),
        ("post", cancel_path),
        ("post", reschedule_path),
    ):
        response = getattr(admin_client, method)(path)
        _assert_denied(
            response,
            status=401,
            message=access_content.ACCESS_SESSION_EXPIRED,
            forbidden=forbidden,
        )
    assert _audit_rows(admin_app) == []
    current = repository.get_appointment_by_id(
        created.id, _database(admin_app)
    )
    assert current is not None and current.status == "confirmed"

    # must_change_password: GET -> 303 /cambio-obligatorio (no audit); POST ->
    # 403 ACCESS_DENIED audited as must_change_password, without effects.
    must_change = _make_account(
        admin_app,
        username="cambiar",
        role="administrator",
        must_change_password=True,
    )
    must_session = _make_session(admin_app, must_change)
    _authorize(admin_client, must_session)

    redirect = admin_client.get(detail_path)
    assert redirect.status_code == 303
    assert redirect.headers["Location"] == "/cambio-obligatorio"
    _assert_headers(redirect)
    assert _audit_rows(admin_app) == []

    denied = admin_client.post(
        cancel_path,
        data={"csrf_token": must_session.session.csrf_token},
    )
    _assert_denied(
        denied,
        status=403,
        message=access_content.ACCESS_DENIED,
        forbidden=forbidden,
    )
    _assert_denial_audit(
        admin_app, reason="must_change_password", account=must_change
    )
    current = repository.get_appointment_by_id(
        created.id, _database(admin_app)
    )
    assert current is not None and current.status == "confirmed"

    # Both internal roles: detail 200, missing reference 404, cancellation 200.
    for username, role, slot in (
        ("admin", "administrator", "11:00"),
        ("psicologa", "psychologist", "11:30"),
    ):
        account = _make_account(admin_app, username=username, role=role)
        created_session = _make_session(admin_app, account)
        _authorize(admin_client, created_session)

        target = _insert_appointment(admin_app, slot)
        target_path = f"/admin/citas/{target.id}"

        detail = admin_client.get(target_path)
        assert detail.status_code == 200, role
        _assert_headers(detail)

        missing = admin_client.get(f"/admin/citas/{MISSING_ID}")
        assert missing.status_code == 404, role

        cancel = admin_client.post(
            f"{target_path}/cancelar",
            data={"csrf_token": created_session.session.csrf_token},
        )
        assert cancel.status_code == 200, role
        assert ac.ADMIN_CANCEL_SUCCESS in cancel.get_data(as_text=True)

        current = repository.get_appointment_by_id(
            target.id, _database(admin_app)
        )
        assert current is not None and current.status == STATUS_CANCELLED


def test_tc_020_025_matriz_csrf_y_reprogramar_018(
    admin_app, admin_client
) -> None:
    """Close the §14.2 gaps of TC-020-025 not covered by the matrix test above.

    * ``POST .../reprogramar`` for both internal roles: ``200`` and a persisted
      effect (old row cancelled, new row confirmed).
    * ``must_change_password`` on ``POST .../reprogramar``: ``403`` without
      effects, with and without CSRF.
    * ``cancelar`` and ``reprogramar`` with and without CSRF, including a foreign
      session token.
    * ``GET /admin/...`` inexistente: anonymous ``401`` and ``must_change``
      ``303`` (both roles already cover the ``404``).
    """
    target = _insert_appointment(admin_app, "08:00")
    detail_path = f"/admin/citas/{target.id}"
    cancel_path = f"{detail_path}/cancelar"
    reschedule_path = f"{detail_path}/reprogramar"
    missing_path = f"/admin/citas/{MISSING_ID}"
    forbidden = (
        PATIENT_NAME,
        PATIENT_EMAIL,
        PATIENT_PHONE,
        DOCUMENT_NUMBER,
        SERVICE_NAME,
        target.time,
        format_spanish_date(target.date),
    )

    def assert_target_untouched() -> None:
        current = repository.get_appointment_by_id(
            target.id, _database(admin_app)
        )
        assert current is not None and current.status == "confirmed"
        assert _appointment_count(admin_app) == 1

    # Anonymous: every route (including the missing reference) is 401 with the
    # session-expired literal, with and without a CSRF field, and no audit row
    # (RF-16 forbids entries without an identifiable actor).
    anonymous_responses = (
        admin_client.get(missing_path),
        admin_client.post(cancel_path),
        admin_client.post(
            cancel_path, data={"csrf_token": "foreign-anonymous-token"}
        ),
        admin_client.post(reschedule_path),
        admin_client.post(
            reschedule_path, data={"csrf_token": "foreign-anonymous-token"}
        ),
    )
    for response in anonymous_responses:
        _assert_denied(
            response,
            status=401,
            message=access_content.ACCESS_SESSION_EXPIRED,
            forbidden=forbidden,
        )
    assert _audit_rows(admin_app) == []
    assert_target_untouched()

    # must_change_password: GET (even on a missing reference) -> 303; every POST
    # (cancel/reschedule) -> 403 with and without CSRF, audited and without
    # effects. The must_change check runs before CSRF, so a valid token does not
    # change the outcome.
    must_change = _make_account(
        admin_app,
        username="cambiar",
        role="administrator",
        must_change_password=True,
    )
    must_session = _make_session(admin_app, must_change)
    _authorize(admin_client, must_session)
    must_csrf = must_session.session.csrf_token

    redirect = admin_client.get(missing_path)
    assert redirect.status_code == 303
    assert redirect.headers["Location"] == "/cambio-obligatorio"
    _assert_headers(redirect)
    assert _audit_rows(admin_app) == []
    assert_target_untouched()

    for path in (cancel_path, reschedule_path):
        for data in (None, {"csrf_token": must_csrf}):
            denied = admin_client.post(path, data=data) if data else (
                admin_client.post(path)
            )
            _assert_denied(
                denied,
                status=403,
                message=access_content.ACCESS_DENIED,
                forbidden=forbidden,
            )
            _assert_latest_denial_audit(
                admin_app, reason="must_change_password", account=must_change
            )
            assert_target_untouched()
    assert len(_audit_rows(admin_app)) == 4

    # Both internal roles: missing reference 404; cancel and reschedule with and
    # without CSRF (including a foreign session token), and with a valid session
    # token the effect is persisted.
    for username, role, slots in (
        ("admin", "administrator", ("09:00", "09:30", "10:00")),
        ("psicologa", "psychologist", ("10:30", "11:00", "11:30")),
    ):
        cancel_slot, reschedule_slot, new_slot = slots
        account = _make_account(admin_app, username=username, role=role)
        created_session = _make_session(admin_app, account)
        _authorize(admin_client, created_session)
        csrf_token = created_session.session.csrf_token

        missing = admin_client.get(missing_path)
        assert missing.status_code == 404, role
        assert ac.ADMIN_APPOINTMENT_NOT_FOUND in missing.get_data(as_text=True)
        _assert_headers(missing)

        cancel_target = _insert_appointment(admin_app, cancel_slot)
        reschedule_target = _insert_appointment(admin_app, reschedule_slot)
        cancel_path_role = f"/admin/citas/{cancel_target.id}/cancelar"
        reschedule_path_role = (
            f"/admin/citas/{reschedule_target.id}/reprogramar"
        )

        # Without CSRF: every POST is a 403 csrf_invalid denial, no effects.
        for path in (cancel_path_role, reschedule_path_role):
            denied = admin_client.post(path)
            _assert_denied(
                denied,
                status=403,
                message=access_content.ACCESS_DENIED,
                forbidden=forbidden,
            )
            _assert_latest_denial_audit(
                admin_app, reason="csrf_invalid", account=account
            )

        # A foreign session token never replaces the current session token.
        other = _make_account(
            admin_app, username=f"otra-{username}", role="psychologist"
        )
        other_session = _make_session(admin_app, other)
        foreign_payload = _reschedule_data(
            other_session.session.csrf_token, slot=new_slot
        )
        for path in (cancel_path_role, reschedule_path_role):
            foreign = admin_client.post(path, data=foreign_payload)
            _assert_denied(
                foreign,
                status=403,
                message=access_content.ACCESS_DENIED,
                forbidden=forbidden,
            )
            _assert_latest_denial_audit(
                admin_app, reason="csrf_invalid", account=account
            )

        for untouched in (cancel_target, reschedule_target):
            current = repository.get_appointment_by_id(
                untouched.id, _database(admin_app)
            )
            assert current is not None and current.status == "confirmed"

        # Valid CSRF: cancellation keeps the 018 literal and the persisted state.
        allowed_cancel = admin_client.post(
            cancel_path_role, data={"csrf_token": csrf_token}
        )
        assert allowed_cancel.status_code == 200, role
        assert ac.ADMIN_CANCEL_SUCCESS in allowed_cancel.get_data(as_text=True)
        _assert_headers(allowed_cancel)
        cancelled = repository.get_appointment_by_id(
            cancel_target.id, _database(admin_app)
        )
        assert cancelled is not None
        assert cancelled.status == STATUS_CANCELLED

        # Valid CSRF: reschedule keeps the 018 rules and creates the new row.
        with mock.patch.object(
            automation_service, "_post_webhook", return_value=200
        ) as post:
            allowed_reschedule = admin_client.post(
                reschedule_path_role,
                data=_reschedule_data(csrf_token, slot=new_slot),
            )
        # The test automation URL is empty: no real HTTP request is attempted.
        post.assert_not_called()
        assert allowed_reschedule.status_code == 200, role
        html = allowed_reschedule.get_data(as_text=True)
        match = re.search(r"Cita reprogramada\. Nueva cita #(\d+)\.", html)
        assert match is not None
        _assert_headers(allowed_reschedule)

        old = repository.get_appointment_by_id(
            reschedule_target.id, _database(admin_app)
        )
        new = repository.get_appointment_by_id(
            int(match.group(1)), _database(admin_app)
        )
        assert old is not None and old.status == STATUS_CANCELLED
        assert new is not None and new.status == "confirmed"
        assert new.time == new_slot


# ---------------------------------------------------------------------------
# TC-020-026 — session + CSRF in the detail; no admin token anywhere
# ---------------------------------------------------------------------------


def test_tc_020_026_detalle_csrf_y_sin_admin_token(
    admin_app, admin_client
) -> None:
    account = _make_account(admin_app)
    created_session = _make_session(admin_app, account)
    _authorize(admin_client, created_session)

    created = _insert_appointment(admin_app)
    detail_path = f"/admin/citas/{created.id}"
    cancel_path = f"{detail_path}/cancelar"

    detail = admin_client.get(detail_path)
    assert detail.status_code == 200
    html = detail.get_data(as_text=True)

    csrf_inputs = re.findall(
        r'<input(?=[^>]*\btype="hidden")'
        r'(?=[^>]*\bname="csrf_token")[^>]*>',
        html,
    )
    assert len(csrf_inputs) == 2
    for csrf_input in csrf_inputs:
        assert f'value="{created_session.session.csrf_token}"' in csrf_input
    assert "admin_token" not in html

    # The old token query/header does not authorize without a session.
    anonymous = admin_app.test_client()
    for response in (
        anonymous.get(detail_path, query_string={"token": "legacy-token"}),
        anonymous.get(detail_path, headers={"X-Admin-Token": "legacy-token"}),
        anonymous.post(
            cancel_path,
            query_string={"token": "legacy-token"},
            headers={"X-Admin-Token": "legacy-token"},
        ),
    ):
        _assert_denied(
            response,
            status=401,
            message=access_content.ACCESS_SESSION_EXPIRED,
            forbidden=(PATIENT_NAME, PATIENT_EMAIL, PATIENT_PHONE),
        )

    # With a session, the legacy token never replaces the CSRF field.
    denied = admin_client.post(
        cancel_path,
        query_string={"token": "legacy-token"},
        headers={"X-Admin-Token": "legacy-token"},
    )
    _assert_denied(
        denied,
        status=403,
        message=access_content.ACCESS_DENIED,
        forbidden=(PATIENT_NAME, PATIENT_EMAIL, PATIENT_PHONE),
    )
    current = repository.get_appointment_by_id(
        created.id, _database(admin_app)
    )
    assert current is not None and current.status == "confirmed"

    # A valid session CSRF field is what authorizes the mutable action.
    allowed = admin_client.post(
        cancel_path,
        headers={"X-Admin-Token": "legacy-token"},
        data={"csrf_token": created_session.session.csrf_token},
    )
    assert allowed.status_code == 200
    assert ac.ADMIN_CANCEL_SUCCESS in allowed.get_data(as_text=True)
    current = repository.get_appointment_by_id(
        created.id, _database(admin_app)
    )
    assert current is not None and current.status == STATUS_CANCELLED


# ---------------------------------------------------------------------------
# TC-020-027 — cancellation with session, literals and CSRF denial audit
# ---------------------------------------------------------------------------


def test_tc_020_027_cancelacion_literales_y_csrf_invalido(
    admin_app, admin_client
) -> None:
    account = _make_account(admin_app)
    created_session = _make_session(admin_app, account)
    _authorize(admin_client, created_session)

    created = _insert_appointment(admin_app)
    cancel_path = f"/admin/citas/{created.id}/cancelar"

    # Missing CSRF: 403, no cancellation, audited csrf_invalid.
    missing = admin_client.post(cancel_path)
    _assert_denied(
        missing,
        status=403,
        message=access_content.ACCESS_DENIED,
        forbidden=(PATIENT_NAME, PATIENT_EMAIL, PATIENT_PHONE),
    )
    _assert_denial_audit(admin_app, reason="csrf_invalid", account=account)
    current = repository.get_appointment_by_id(
        created.id, _database(admin_app)
    )
    assert current is not None and current.status == "confirmed"

    # Foreign CSRF: same denial and no effect.
    other = _make_account(admin_app, username="otra", role="psychologist")
    other_session = _make_session(admin_app, other)
    foreign = admin_client.post(
        cancel_path,
        data={"csrf_token": other_session.session.csrf_token},
    )
    _assert_denied(
        foreign,
        status=403,
        message=access_content.ACCESS_DENIED,
        forbidden=(PATIENT_NAME, PATIENT_EMAIL, PATIENT_PHONE),
    )
    rows = _audit_rows(admin_app)
    assert len(rows) == 2
    assert all(
        row.action == "access_denied"
        and row.result == "denied"
        and row.reason == "csrf_invalid"
        and row.actor_account_id == account.id
        for row in rows
    )
    current = repository.get_appointment_by_id(
        created.id, _database(admin_app)
    )
    assert current is not None and current.status == "confirmed"

    # Valid CSRF: the 018 cancellation literal and effect are preserved.
    allowed = admin_client.post(
        cancel_path,
        data={"csrf_token": created_session.session.csrf_token},
    )
    assert allowed.status_code == 200
    assert ac.ADMIN_CANCEL_SUCCESS in allowed.get_data(as_text=True)
    current = repository.get_appointment_by_id(
        created.id, _database(admin_app)
    )
    assert current is not None and current.status == STATUS_CANCELLED

    # Re-posting is the safe conflict literal, not a second cancellation.
    repeat = admin_client.post(
        cancel_path,
        data={"csrf_token": created_session.session.csrf_token},
    )
    assert repeat.status_code == 200
    repeat_html = repeat.get_data(as_text=True)
    assert ac.ADMIN_MSG_ALREADY_CANCELLED in repeat_html
    assert ac.ADMIN_CANCEL_SUCCESS not in repeat_html


# ---------------------------------------------------------------------------
# TC-020-028 — reschedule with session keeps the 018 rules and conflicts
# ---------------------------------------------------------------------------


def test_tc_020_028_reprogramacion_conflicto_y_validacion(
    admin_app, admin_client
) -> None:
    account = _make_account(admin_app)
    created_session = _make_session(admin_app, account)
    _authorize(admin_client, created_session)
    csrf_token = created_session.session.csrf_token

    target = _insert_appointment(admin_app, "09:00")
    _insert_appointment(admin_app, "14:00")

    # Occupied slot: the literal is preserved and the old row is untouched.
    conflict = admin_client.post(
        f"/admin/citas/{target.id}/reprogramar",
        data=_reschedule_data(csrf_token, slot="14:00"),
    )
    assert conflict.status_code == 200
    conflict_html = conflict.get_data(as_text=True)
    assert ac.ADMIN_SLOT_TAKEN in conflict_html
    current = repository.get_appointment_by_id(
        target.id, _database(admin_app)
    )
    assert current is not None and current.status == "confirmed"

    # Invalid data: the detail is re-rendered with validation feedback and
    # nothing is cancelled.
    invalid = admin_client.post(
        f"/admin/citas/{target.id}/reprogramar",
        data={"csrf_token": csrf_token, "service": "", "date": "", "time": ""},
    )
    assert invalid.status_code == 200
    invalid_html = invalid.get_data(as_text=True)
    assert "appointment__error" in invalid_html
    current = repository.get_appointment_by_id(
        target.id, _database(admin_app)
    )
    assert current is not None and current.status == "confirmed"


# ---------------------------------------------------------------------------
# TC-020-031 — cancellation audit shares the cancellation transaction
# ---------------------------------------------------------------------------


def test_tc_020_031_cancelacion_auditada_en_la_misma_transaccion(
    admin_app, admin_client, monkeypatch
) -> None:
    account = _make_account(admin_app)
    created_session = _make_session(admin_app, account)
    _authorize(admin_client, created_session)
    csrf_token = created_session.session.csrf_token

    created = _insert_appointment(admin_app, "09:00")
    response = admin_client.post(
        f"/admin/citas/{created.id}/cancelar",
        data={"csrf_token": csrf_token},
    )
    assert response.status_code == 200
    assert ac.ADMIN_CANCEL_SUCCESS in response.get_data(as_text=True)

    rows = [
        row
        for row in _audit_rows(admin_app)
        if row.action == "appointment_cancel"
    ]
    assert len(rows) == 1
    entry = rows[0]
    assert entry.result == "success"
    assert entry.reason is None
    assert entry.actor_username == account.username
    assert entry.actor_account_id == account.id
    assert entry.resource_type == "appointment"
    assert entry.resource_id == str(created.id)
    current = repository.get_appointment_by_id(
        created.id, _database(admin_app)
    )
    assert current is not None and current.status == STATUS_CANCELLED
    assert _event_counts(admin_app).get("appointment.cancelled") == 1

    # Forced audit-insert failure inside the cancellation transaction: the
    # UPDATE and the pending event must roll back together with the audit row.
    victim = _insert_appointment(admin_app, "09:30")

    def _fail_audit(*_args: object, **_kwargs: object) -> int:
        raise RuntimeError("audit insert failed")

    monkeypatch.setattr(access_repository, "insert_audit", _fail_audit)
    failed = admin_client.post(
        f"/admin/citas/{victim.id}/cancelar",
        data={"csrf_token": csrf_token},
    )

    assert failed.status_code == 503
    assert access_content.ACCESS_OPERATION_FAILED in failed.get_data(
        as_text=True
    )
    _assert_headers(failed)
    victim_current = repository.get_appointment_by_id(
        victim.id, _database(admin_app)
    )
    assert victim_current is not None
    assert victim_current.status == "confirmed"
    assert _event_counts(admin_app).get("appointment.cancelled") == 1
    victim_rows = [
        row
        for row in _audit_rows(admin_app)
        if row.action == "appointment_cancel"
        and row.resource_id == str(victim.id)
    ]
    assert victim_rows == []


def test_tc_020_031_fallo_no_auditoria_conserva_su_tipo(admin_app) -> None:
    """Only the audit INSERT is translated to ``AuditUnavailable``.

    A REAL ``UNIQUE(event_id)`` violation in the pending-event INSERT (no
    persistence mock) must keep its driver type. Otherwise a non-audit failure
    would be hidden behind an "audit unavailable" 503.
    """
    import psycopg.errors as pg_errors

    from consultorio.persistence import automation_events_repository as events_repo
    from consultorio.services.audit_service import AuditEntry

    account = _make_account(admin_app)
    created = _insert_appointment(admin_app, "11:30")
    event_id = f"appointment.cancelled:{created.id}:v1"
    assert (
        events_repo.insert_event(
            event_id,
            "appointment.cancelled",
            1,
            created.id,
            _database(admin_app),
        )
        is True
    )
    entry = AuditEntry(
        action="appointment_cancel",
        result="success",
        actor_username=account.username,
        actor_account_id=account.id,
        resource_type="appointment",
        resource_id=str(created.id),
    )

    with pytest.raises(pg_errors.UniqueViolation):
        admin_module.cancel_appointment(
            created.id,
            _database(admin_app),
            "",
            3.0,
            "",
            audit_entry=entry,
        )

    current = repository.get_appointment_by_id(
        created.id, _database(admin_app)
    )
    assert current is not None and current.status == "confirmed"
    assert [
        row
        for row in _audit_rows(admin_app)
        if row.action == "appointment_cancel"
    ] == []


# ---------------------------------------------------------------------------
# TC-020-030 — cancellation and reschedule are fail-closed on audit outage
# ---------------------------------------------------------------------------


def test_tc_020_030_fallo_auditoria_bloquea_cancelar_y_reprogramar(
    admin_app, admin_client, monkeypatch
) -> None:
    account = _make_account(admin_app)
    created_session = _make_session(admin_app, account)
    _authorize(admin_client, created_session)
    csrf_token = created_session.session.csrf_token

    def _fail_audit(*_args: object, **_kwargs: object) -> int:
        raise RuntimeError("audit insert failed")

    # Cancellation: the audit row is part of the business transaction.
    cancel_target = _insert_appointment(admin_app, "10:00")
    monkeypatch.setattr(access_repository, "insert_audit", _fail_audit)
    cancelled = admin_client.post(
        f"/admin/citas/{cancel_target.id}/cancelar",
        data={"csrf_token": csrf_token},
    )
    assert cancelled.status_code == 503
    assert access_content.ACCESS_OPERATION_FAILED in cancelled.get_data(
        as_text=True
    )
    _assert_headers(cancelled)
    current = repository.get_appointment_by_id(
        cancel_target.id, _database(admin_app)
    )
    assert current is not None and current.status == "confirmed"
    assert _event_counts(admin_app) == {}
    assert _audit_rows(admin_app) == []

    # Reschedule: the ``pending`` row is written before any effect; if that
    # insert fails nothing is cancelled or created.
    monkeypatch.undo()
    reschedule_target = _insert_appointment(admin_app, "11:00")
    appointments_before = _appointment_count(admin_app)
    monkeypatch.setattr(audit_service, "insert_audit", _fail_audit)
    rescheduled = admin_client.post(
        f"/admin/citas/{reschedule_target.id}/reprogramar",
        data=_reschedule_data(csrf_token, slot="11:30"),
    )
    assert rescheduled.status_code == 503
    assert access_content.ACCESS_OPERATION_FAILED in rescheduled.get_data(
        as_text=True
    )
    _assert_headers(rescheduled)
    current = repository.get_appointment_by_id(
        reschedule_target.id, _database(admin_app)
    )
    assert current is not None and current.status == "confirmed"
    assert _appointment_count(admin_app) == appointments_before
    assert _event_counts(admin_app) == {}
    assert _audit_rows(admin_app) == []


# ---------------------------------------------------------------------------
# TC-020-032 — reschedule uses one pending row closed to success/partial
# ---------------------------------------------------------------------------


def test_tc_020_032_reprogramacion_pending_exito_y_parcial(
    admin_app, admin_client, monkeypatch
) -> None:
    account = _make_account(admin_app)
    created_session = _make_session(admin_app, account)
    _authorize(admin_client, created_session)
    csrf_token = created_session.session.csrf_token

    def _reschedule_rows(app, appointment_id: int) -> list:
        return [
            row
            for row in _audit_rows(app)
            if row.action == "appointment_reschedule"
            and row.resource_id == str(appointment_id)
        ]

    # Success: the pending row exists before cancel_appointment() has any
    # effect and is closed in place to success afterwards.
    target = _insert_appointment(admin_app, "09:00")
    observed: list[str] = []
    real_cancel = admin_module.cancel_appointment

    def spy_cancel(*args: object, **kwargs: object):
        pending = _reschedule_rows(admin_app, target.id)
        assert len(pending) == 1
        assert pending[0].result == "pending"
        observed.append(pending[0].result)
        return real_cancel(*args, **kwargs)

    monkeypatch.setattr(admin_module, "cancel_appointment", spy_cancel)
    success = admin_client.post(
        f"/admin/citas/{target.id}/reprogramar",
        data=_reschedule_data(csrf_token, slot="14:30"),
    )
    assert success.status_code == 200
    assert re.search(
        r"Cita reprogramada\. Nueva cita #(\d+)\.",
        success.get_data(as_text=True),
    ) is not None
    assert observed == ["pending"]
    rows = _reschedule_rows(admin_app, target.id)
    assert len(rows) == 1
    assert rows[0].result == "success"
    assert rows[0].reason is None

    # Partial: the slot is lost after the cancellation. The single row is
    # closed as partial/slot_taken and no second reschedule row is written.
    monkeypatch.undo()
    race_target = _insert_appointment(admin_app, "15:30")
    monkeypatch.setattr(
        admin_module, "create_booking", lambda *_args, **_kwargs: SLOT_TAKEN
    )
    partial = admin_client.post(
        f"/admin/citas/{race_target.id}/reprogramar",
        data=_reschedule_data(csrf_token, slot="16:00"),
    )
    assert partial.status_code == 200
    assert ac.ADMIN_SLOT_TAKEN in partial.get_data(as_text=True)
    current = repository.get_appointment_by_id(
        race_target.id, _database(admin_app)
    )
    assert current is not None and current.status == STATUS_CANCELLED
    rows = _reschedule_rows(admin_app, race_target.id)
    assert len(rows) == 1
    assert rows[0].result == "partial"
    assert rows[0].reason == "slot_taken"

    # Final close failure after the effects: the appointment is already
    # rescheduled, the row stays visible as pending and the answer is 503.
    monkeypatch.undo()
    closing_target = _insert_appointment(admin_app, "10:00")
    appointments_before = _appointment_count(admin_app)

    def _fail_close(*_args: object, **_kwargs: object) -> bool:
        raise RuntimeError("audit close failed")

    monkeypatch.setattr(
        audit_service, "update_audit_result", _fail_close
    )
    closing = admin_client.post(
        f"/admin/citas/{closing_target.id}/reprogramar",
        data=_reschedule_data(csrf_token, slot="10:30"),
    )
    assert closing.status_code == 503
    assert access_content.ACCESS_OPERATION_FAILED in closing.get_data(
        as_text=True
    )
    _assert_headers(closing)
    current = repository.get_appointment_by_id(
        closing_target.id, _database(admin_app)
    )
    assert current is not None and current.status == STATUS_CANCELLED
    assert _appointment_count(admin_app) == appointments_before + 1
    rows = _reschedule_rows(admin_app, closing_target.id)
    assert len(rows) == 1
    assert rows[0].result == "pending"


def test_tc_020_032_reprogramacion_parcial_persistencia_indisponible(
    admin_app, admin_client, monkeypatch
) -> None:
    """``create_booking`` outage after cancelling: partial/persistence_unavailable.

    The original appointment is already cancelled, so the single ``pending``
    audit row is closed to ``partial/persistence_unavailable`` before the
    ``PersistenceUnavailable`` reaches the global handler. That handler (not the
    route's ``AuditUnavailable`` path) answers ``503`` with the persistence
    literal, never ``ACCESS_OPERATION_FAILED``.
    """
    account = _make_account(admin_app)
    created_session = _make_session(admin_app, account)
    _authorize(admin_client, created_session)

    target = _insert_appointment(admin_app, "09:00")
    appointments_before = _appointment_count(admin_app)

    def _fail_create(*_args: object, **_kwargs: object):
        raise PersistenceUnavailable("database down")

    monkeypatch.setattr(admin_module, "create_booking", _fail_create)
    response = admin_client.post(
        f"/admin/citas/{target.id}/reprogramar",
        data=_reschedule_data(
            created_session.session.csrf_token, slot="15:00"
        ),
    )

    assert response.status_code == 503
    html = response.get_data(as_text=True)
    assert MSG_PERSISTENCE_UNAVAILABLE in html
    assert access_content.ACCESS_OPERATION_FAILED not in html
    _assert_headers(response)

    # The cancellation already happened and no new appointment was created.
    current = repository.get_appointment_by_id(
        target.id, _database(admin_app)
    )
    assert current is not None and current.status == STATUS_CANCELLED
    assert _appointment_count(admin_app) == appointments_before

    rows = [
        row
        for row in _audit_rows(admin_app)
        if row.action == "appointment_reschedule"
    ]
    assert len(rows) == 1
    entry = rows[0]
    assert entry.result == "partial"
    assert entry.reason == "persistence_unavailable"
    assert entry.actor_username == account.username
    assert entry.actor_account_id == account.id
    assert entry.resource_type == "appointment"
    assert entry.resource_id == str(target.id)
    stored = " ".join(
        str(value)
        for value in (
            entry.action,
            entry.result,
            entry.reason,
            entry.actor_username,
            entry.resource_type,
            entry.resource_id,
        )
        if value is not None
    )
    for value in (PATIENT_NAME, PATIENT_EMAIL, PATIENT_PHONE, DOCUMENT_NUMBER):
        assert value not in stored


def test_tc_020_032_reprogramacion_parcial_creacion_fallida(
    admin_app, admin_client, monkeypatch
) -> None:
    """Generic ``create_booking`` failure: partial/create_failed and re-raise.

    ``TESTING=True`` propagates the ``RuntimeError`` from the POST, but the
    ``pending`` row is first closed to ``partial/create_failed``. The original
    row stays cancelled, no new appointment exists and the row keeps only the
    session actor and the internal id (no PII).
    """
    account = _make_account(admin_app)
    created_session = _make_session(admin_app, account)
    _authorize(admin_client, created_session)

    target = _insert_appointment(admin_app, "09:00")
    appointments_before = _appointment_count(admin_app)

    def _fail_create(*_args: object, **_kwargs: object):
        raise RuntimeError("create failed")

    monkeypatch.setattr(admin_module, "create_booking", _fail_create)
    with pytest.raises(RuntimeError):
        admin_client.post(
            f"/admin/citas/{target.id}/reprogramar",
            data=_reschedule_data(
                created_session.session.csrf_token, slot="15:00"
            ),
        )

    current = repository.get_appointment_by_id(
        target.id, _database(admin_app)
    )
    assert current is not None and current.status == STATUS_CANCELLED
    assert _appointment_count(admin_app) == appointments_before

    rows = [
        row
        for row in _audit_rows(admin_app)
        if row.action == "appointment_reschedule"
    ]
    assert len(rows) == 1
    entry = rows[0]
    assert entry.result == "partial"
    assert entry.reason == "create_failed"
    assert entry.actor_username == account.username
    assert entry.actor_account_id == account.id
    assert entry.resource_type == "appointment"
    assert entry.resource_id == str(target.id)
    stored = " ".join(
        str(value)
        for value in (
            entry.action,
            entry.result,
            entry.reason,
            entry.actor_username,
            entry.resource_type,
            entry.resource_id,
        )
        if value is not None
    )
    for value in (PATIENT_NAME, PATIENT_EMAIL, PATIENT_PHONE, DOCUMENT_NUMBER):
        assert value not in stored


# ---------------------------------------------------------------------------
# TC-020-043 — detail read is audited best-effort, never blocking the GET
# ---------------------------------------------------------------------------


def test_tc_020_043_detalle_auditado_best_effort(
    admin_app, admin_client, monkeypatch, caplog
) -> None:
    account = _make_account(admin_app)
    created_session = _make_session(admin_app, account)
    _authorize(admin_client, created_session)

    created = _insert_appointment(admin_app, "09:00")
    found = admin_client.get(f"/admin/citas/{created.id}")
    assert found.status_code == 200

    rows = [
        row
        for row in _audit_rows(admin_app)
        if row.action == "appointment_detail"
    ]
    assert len(rows) == 1
    assert rows[0].result == "success"
    assert rows[0].reason is None
    assert rows[0].actor_username == account.username
    assert rows[0].actor_account_id == account.id
    assert rows[0].resource_type == "appointment"
    assert rows[0].resource_id == str(created.id)

    missing = admin_client.get(f"/admin/citas/{MISSING_ID}")
    assert missing.status_code == 404
    rows = [
        row
        for row in _audit_rows(admin_app)
        if row.action == "appointment_detail"
    ]
    assert len(rows) == 2
    assert rows[0].result == "failure"
    assert rows[0].reason == "not_found"
    assert rows[0].resource_id == str(MISSING_ID)

    # Forced audit failure: the 404 still renders, the row is not written and
    # the WARNING carries only action/actor/reason/exception class.
    def _fail_audit(*_args: object, **_kwargs: object) -> int:
        raise RuntimeError("audit insert failed")

    monkeypatch.setattr(audit_service, "insert_audit", _fail_audit)
    with caplog.at_level(
        logging.WARNING, logger="consultorio.services.audit_service"
    ):
        degraded = admin_client.get(f"/admin/citas/{MISSING_ID}")
    assert degraded.status_code == 404
    assert ac.ADMIN_APPOINTMENT_NOT_FOUND in degraded.get_data(as_text=True)
    assert len(
        [
            row
            for row in _audit_rows(admin_app)
            if row.action == "appointment_detail"
        ]
    ) == 2
    warnings = [
        record
        for record in caplog.records
        if record.name == "consultorio.services.audit_service"
    ]
    assert warnings
    message = warnings[-1].getMessage()
    assert "appointment_detail" in message
    assert account.username in message
    assert "not_found" in message
    assert "RuntimeError" in message
    assert PATIENT_NAME not in message
    assert PATIENT_EMAIL not in message
    assert DOCUMENT_NUMBER not in message
