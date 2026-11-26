"""Shared helpers: structured errors, time, cache, service-write guard, audit."""
from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import date, datetime

import frappe
from frappe.utils import cint, get_datetime, now_datetime, nowdate


# ----------------------------------------------------------------------- errors
class TCError(frappe.ValidationError):
    """Base for structured Tesseract Central errors. `code` is part of the API contract."""

    code = "validation"
    http_status_code = 417


class TCValidationError(TCError):
    code = "validation"
    http_status_code = 417


class TCNotFound(TCError):
    """Also used for 'not authorised to know it exists' so nothing leaks."""

    code = "not_found"
    http_status_code = 404


class TCForbidden(TCError):
    code = "forbidden"
    http_status_code = 403


class TCInvalidTransition(TCError):
    code = "invalid_transition"
    http_status_code = 409


class TCConflict(TCError):
    code = "conflict"
    http_status_code = 409


class TCRateLimited(TCError):
    code = "rate_limit"
    http_status_code = 429


def throw(exc_cls, message, **details):
    """Raise a structured error. `details` is attached to the response for API consumers."""
    frappe.local.response["tc_error"] = {"code": exc_cls.code, **details}
    raise exc_cls(message)


# ------------------------------------------------------------------------- time
def utcnow() -> datetime:
    """Frappe stores naive datetimes in the site time zone. TC sites run in UTC (ADR-001)."""
    return now_datetime()


def today() -> date:
    return get_datetime(nowdate()).date()


# ------------------------------------------------------------------------ cache
def cache():
    c = frappe.cache
    return c() if callable(c) else c


# ---------------------------------------------------------------- service write
@contextmanager
def service_write():
    """Mark the enclosed block as legitimate ticket-service mutation.

    Controllers of protected DocTypes reject writes outside this block so generic REST /
    Desk routes cannot change state, owners, or events directly.
    """
    prior = getattr(frappe.flags, "tc_service_write", False)
    frappe.flags.tc_service_write = True
    try:
        yield
    finally:
        frappe.flags.tc_service_write = prior


def require_service_write(doc):
    if getattr(frappe.flags, "tc_service_write", False) or frappe.flags.in_install or frappe.flags.in_migrate:
        return
    frappe.throw(
        f"{doc.doctype} records are changed through the ticketing service only.",
        frappe.PermissionError,
    )


def forbid_delete(doc, method=None):
    frappe.throw(f"{doc.doctype} records cannot be deleted.", frappe.PermissionError)


# ------------------------------------------------------------------------ audit
def to_json(value) -> str | None:
    if value is None:
        return None
    return json.dumps(value, default=str, sort_keys=True)


def audit(action, ref_doctype=None, ref_name=None, before=None, after=None, reason=None, outcome="Success"):
    """Append an audit event. Never raises into the caller's business flow."""
    try:
        doc = frappe.get_doc(
            {
                "doctype": "TC Audit Event",
                "occurred_at": utcnow(),
                "actor_user": frappe.session.user,
                "action": action,
                "ref_doctype": ref_doctype,
                "ref_name": ref_name,
                "before_json": to_json(before),
                "after_json": to_json(after),
                "reason": reason,
                "outcome": outcome,
                "correlation_id": getattr(frappe.local, "tc_correlation_id", None),
            }
        )
        doc.flags.tc_audit_write = True
        doc.insert(ignore_permissions=True)
    except Exception:  # pragma: no cover - audit must not break the primary flow
        frappe.log_error(title="TC audit write failed", message=frappe.get_traceback())


def clamp_page(limit, default=None, maximum=None) -> int:
    from tesseract_central.utils import config

    default = default or config.get_int("default_page_size")
    maximum = maximum or config.get_int("max_page_size")
    n = cint(limit) or default
    return max(1, min(n, maximum))


def check_len(value, name, maximum):
    if value and len(value) > maximum:
        throw(TCValidationError, f"{name} is too long (max {maximum} characters).", field=name)
