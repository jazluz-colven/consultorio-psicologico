"""Admin appointment management routes (HU-018, specs 018/020).

Minimal internal surface protected by the Spec 020 session, role and CSRF
guard: the detail view with the mandatory summary and both forms (RF-2), the
delegated cancellation (RF-3) and the reschedule flow built on the Spec
010/017 services (RF-4..RF-6). The shared token is no longer read here; the
variable itself is retired later (Spec 020 T20).

Plan decisions applied here:

- **D1**: blueprint ``admin`` with ``url_prefix="/admin"``. The POST renders
  the result directly (200); no PRG.
- **Spec 020 guard**: ``protect_internal_blueprint`` is applied once at import
  time, before ``create_app`` registers the blueprint. Anonymous requests get
  ``401`` with the session-expired literal; ``must_change_password`` redirects
  safe GET and rejects mutable requests; the role must be internal; every
  mutable request must carry the session ``csrf_token``. Denials are audited
  and carry ``Cache-Control: no-store`` and ``Referrer-Policy: no-referrer``.
- **D3**: cancel loads the row first (404 when missing); an already cancelled
  row answers the Q2 literal without calling the service; otherwise the
  cancellation is delegated verbatim to ``cancel_appointment()``.
- **D4/D5**: reschedule stops on an already cancelled row, copies the five
  real patient fields, validates in the server, checks the new slot, cancels
  the old row and only then delegates creation to ``create_booking()`` with the
  cancellation URL builder. A cancellation is never reverted.
- **D7/D8**: available/processing/success/conflict/error map to the detail,
  the rendered result and the literals; no copy lives in this module.
- **D12**: no token, CSRF value, session token or personal data is logged.
"""

from flask import Blueprint, current_app, g, render_template, request, url_for

from consultorio.content.admin_content import (
    ADMIN_APPOINTMENT_NOT_FOUND,
    ADMIN_BACK_BUTTON,
    ADMIN_CANCEL_BUTTON,
    ADMIN_CANCEL_NOTICE,
    ADMIN_CANCEL_SUCCESS,
    ADMIN_CANCEL_TITLE,
    ADMIN_LABEL_NEW_DATE,
    ADMIN_LABEL_PATIENT,
    ADMIN_LABEL_SERVICE,
    ADMIN_LABEL_STATUS,
    ADMIN_LABEL_SUMMARY,
    ADMIN_LABEL_TIME,
    ADMIN_MSG_ALREADY_CANCELLED,
    ADMIN_PAGE_TITLE,
    ADMIN_RESCHEDULE_BUTTON,
    ADMIN_RESCHEDULE_NOTICE,
    ADMIN_RESCHEDULE_SUCCESS_TEMPLATE,
    ADMIN_RESCHEDULE_TITLE,
    ADMIN_SLOT_TAKEN,
)
from consultorio.content.appointment_content import (
    BOOKING_BLOCK_AFTERNOON,
    BOOKING_BLOCK_MORNING,
    BOOKING_HOURS,
    STATUS_CANCELLED,
    STATUS_CANCELLED_LABEL,
    STATUS_CONFIRMED_LABEL,
)
from consultorio.content.cancellation_content import LABEL_DATE
from consultorio.content.services_catalog import SERVICES_CATALOG
from consultorio.persistence import appointments_repository as repository
from consultorio.persistence.appointments_repository import get_appointment_by_id
from consultorio.services.appointment_service import (
    ALREADY_CANCELLED,
    APPOINTMENT_NOT_FOUND,
    SLOT_TAKEN,
    cancel_appointment,
    create_booking,
    validate_booking,
)
from consultorio.services.email_service import format_spanish_date
from consultorio.services.home_service import get_home_view
from consultorio.web.access import protect_internal_blueprint
from consultorio.web.persistence import get_database

bp = Blueprint("admin", __name__, url_prefix="/admin")


def _automation_settings() -> tuple[str, float, str]:
    """Webhook settings forwarded to the Spec 010 service (plan D3)."""
    return (
        current_app.config["AUTOMATION_WEBHOOK_URL"],
        current_app.config["AUTOMATION_TIMEOUT_SECONDS"],
        current_app.config["AUTOMATION_WEBHOOK_AUTH_HEADER"],
    )


def _render_admin(template: str, status: int = 200, **context):
    """Render an admin screen and apply the no-cache privacy headers (RNF-14)."""
    response = current_app.make_response(
        render_template(template, view=get_home_view(), **context)
    )
    response.status_code = status
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def _render_result(message: str, status: int = 200):
    return _render_admin(
        "admin/result.html",
        status,
        page_title=ADMIN_PAGE_TITLE,
        message=message,
        back_button=ADMIN_BACK_BUTTON,
    )


def _render_detail(appointment, errors=None, values=None, status: int = 200):
    """Render the detail screen, optionally with validation feedback (D4/D7)."""
    is_cancelled = appointment.status == STATUS_CANCELLED
    return _render_admin(
        "admin/appointment_detail.html",
        status,
        page_title=ADMIN_PAGE_TITLE,
        appointment=appointment,
        service_name=str(SERVICES_CATALOG[appointment.service]["name"]),
        formatted_date=format_spanish_date(appointment.date),
        status_label=(
            STATUS_CANCELLED_LABEL if is_cancelled else STATUS_CONFIRMED_LABEL
        ),
        is_cancelled=is_cancelled,
        errors=errors,
        values=values,
        csrf_token=g.access_session.session.csrf_token,
        back_button=ADMIN_BACK_BUTTON,
        services=SERVICES_CATALOG,
        booking_hours=BOOKING_HOURS,
        block_morning=BOOKING_BLOCK_MORNING,
        block_afternoon=BOOKING_BLOCK_AFTERNOON,
        cancel_title=ADMIN_CANCEL_TITLE,
        cancel_notice=ADMIN_CANCEL_NOTICE,
        cancel_button=ADMIN_CANCEL_BUTTON,
        reschedule_title=ADMIN_RESCHEDULE_TITLE,
        reschedule_notice=ADMIN_RESCHEDULE_NOTICE,
        reschedule_button=ADMIN_RESCHEDULE_BUTTON,
        label_patient=ADMIN_LABEL_PATIENT,
        label_service=ADMIN_LABEL_SERVICE,
        label_date=LABEL_DATE,
        label_new_date=ADMIN_LABEL_NEW_DATE,
        label_time=ADMIN_LABEL_TIME,
        label_status=ADMIN_LABEL_STATUS,
        summary_title=ADMIN_LABEL_SUMMARY,
    )


@bp.get("/citas/<int:cita_id>")
def detail(cita_id: int):
    """Summary plus both forms (RF-2); no operative forms when cancelled."""
    appointment = get_appointment_by_id(cita_id, get_database())
    if appointment is None:
        return _render_result(ADMIN_APPOINTMENT_NOT_FOUND, 404)

    return _render_detail(appointment)


@bp.post("/citas/<int:cita_id>/cancelar")
def cancel(cita_id: int):
    """Delegate the cancellation to the Spec 010 service (RF-3, D3)."""
    appointment = get_appointment_by_id(cita_id, get_database())
    if appointment is None:
        return _render_result(ADMIN_APPOINTMENT_NOT_FOUND, 404)

    if appointment.status == STATUS_CANCELLED:
        # Conflict resolved without calling the service (D3).
        return _render_result(ADMIN_MSG_ALREADY_CANCELLED, 200)

    automation_url, automation_timeout, automation_auth_header = (
        _automation_settings()
    )
    result = cancel_appointment(
        cita_id,
        get_database(),
        automation_url,
        automation_timeout,
        automation_auth_header,
    )

    if result == APPOINTMENT_NOT_FOUND:
        return _render_result(ADMIN_APPOINTMENT_NOT_FOUND, 404)
    if result == ALREADY_CANCELLED:
        return _render_result(ADMIN_MSG_ALREADY_CANCELLED, 200)
    return _render_result(ADMIN_CANCEL_SUCCESS, 200)


@bp.post("/citas/<int:cita_id>/reprogramar")
def reschedule(cita_id: int):
    """Cancel the current appointment and register a new one (RF-4..RF-6).

    The order follows plan D4: guards → already-cancelled short circuit →
    build data (D5) → server validation → availability check → cancel →
    create. A cancellation is never reverted (RF-6).
    """
    appointment = get_appointment_by_id(cita_id, get_database())
    if appointment is None:
        return _render_result(ADMIN_APPOINTMENT_NOT_FOUND, 404)

    if appointment.status == STATUS_CANCELLED:
        # Stop before validating, checking the slot or cancelling anything (D4).
        return _render_result(ADMIN_MSG_ALREADY_CANCELLED, 200)

    data = {
        "document_type": appointment.document_type,
        "document_number": appointment.document_number,
        "patient_name": appointment.patient_name,
        "email": appointment.email,
        "phone": appointment.phone,
        "service": request.form.get("service", ""),
        "date": request.form.get("date", ""),
        "time": request.form.get("time", ""),
    }

    errors = validate_booking(data)
    if errors:
        # Server-side Spec 004 validation; nothing is cancelled (D4).
        return _render_detail(appointment, errors=errors, values=data)

    if repository.is_slot_taken(
        data["service"], data["date"], data["time"], get_database()
    ):
        return _render_result(ADMIN_SLOT_TAKEN, 200)

    automation_url, automation_timeout, automation_auth_header = (
        _automation_settings()
    )
    result = cancel_appointment(
        cita_id,
        get_database(),
        automation_url,
        automation_timeout,
        automation_auth_header,
    )
    if result == APPOINTMENT_NOT_FOUND:
        return _render_result(ADMIN_APPOINTMENT_NOT_FOUND, 404)
    if result == ALREADY_CANCELLED:
        return _render_result(ADMIN_MSG_ALREADY_CANCELLED, 200)

    new_appointment = create_booking(
        data,
        get_database(),
        automation_url,
        automation_timeout,
        automation_auth_header,
        cancellation_url_builder=lambda new_id: url_for(
            "cancellation.verify", cita_id=new_id, _external=True
        ),
    )
    if new_appointment == SLOT_TAKEN:
        # Race lost after cancelling: the earlier cancellation remains (RF-6).
        return _render_result(ADMIN_SLOT_TAKEN, 200)

    return _render_result(
        ADMIN_RESCHEDULE_SUCCESS_TEMPLATE.format(id=new_appointment.id), 200
    )


# Spec 020 T18: protect every 018 route with the shared session/role/CSRF guard.
# This runs once at import time, and ``create_app`` imports this module before
# ``app.register_blueprint(admin_bp)``, so the guard is registered exactly once
# and never accumulates across application factories.
protect_internal_blueprint(bp)
