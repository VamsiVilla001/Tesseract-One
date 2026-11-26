"""Administration API for operational configuration (TC Settings, TC Priority).

Readable and writable by TC Ticket Configurator and TC Org Admin only. Every change goes through
the DocType validation (including the file-type safety floor) and is audited with before/after.
"""
from __future__ import annotations

import json

import frappe

from tesseract_central.api._base import endpoint, parse_json
from tesseract_central.permissions import roles as R
from tesseract_central.tc_admin.doctype.tc_settings.tc_settings import NEVER_ALLOWED
from tesseract_central.utils import config
from tesseract_central.utils.common import TCConflict, TCForbidden, TCNotFound, TCValidationError, audit, throw

ADMIN_ROLES = {R.ROLE_CONFIGURATOR, R.ROLE_ORG_ADMIN}
SCALARS = (
    "allowed_extensions", "max_attachment_mb", "count_cap", "default_page_size", "max_page_size", "export_max_rows",
    "max_description_chars", "max_body_chars", "max_reason_chars", "max_field_text_chars", "max_custom_json_kb",
    "idempotency_retention_days", "outbox_delivered_days", "outbox_dead_days", "retention_batch",
    "outbox_max_attempts", "outbox_batch", "sweep_batch", "default_rate_limit", "default_rate_window_seconds",
    "import_max_rows", "import_max_mb",
)


def _admin():
    if not (ADMIN_ROLES & set(frappe.get_roles())):
        throw(TCForbidden, "Only configurators and organisation administrators can manage settings.")


def _snapshot(doc) -> dict:
    out = {k: doc.get(k) for k in SCALARS}
    out["rate_limits"] = [{"bucket": r.bucket, "max_requests": r.max_requests, "window_seconds": r.window_seconds} for r in doc.rate_limits]
    out["import_profile_json"] = doc.import_profile_json
    return out


@endpoint(bucket="settings")
def get():
    _admin()
    doc = frappe.get_doc("TC Settings")
    return {
        "settings": _snapshot(doc),
        "baseline": {**config.baseline()["settings"], "rate_limits": config.baseline()["rate_limits"],
                     "import_profile_json": json.dumps(config.baseline()["import_profile"], indent=1)},
        "labels": {f.fieldname: f.label for f in doc.meta.fields},
        "help": {f.fieldname: f.description for f in doc.meta.fields if f.description},
        "modified": str(doc.modified),
        "priorities": frappe.db.get_all("TC Priority", ["name", "priority_name", "rank", "is_active", "is_default"], order_by="`rank` asc"),
        "never_allowed_extensions": sorted(NEVER_ALLOWED),
    }


@endpoint(("POST",), bucket="settings")
def update(values, expected_modified):
    """Save changed settings. `expected_modified` guards against two admins overwriting each other."""
    _admin()
    values = parse_json(values, "values", {})
    unknown = set(values) - set(SCALARS) - {"rate_limits", "import_profile_json"}
    if unknown:
        throw(TCValidationError, f"Unknown settings: {', '.join(sorted(unknown))}.", field=sorted(unknown)[0])
    doc = frappe.get_doc("TC Settings")
    if str(doc.modified) != str(expected_modified):
        throw(TCConflict, "Settings were changed by someone else. Reload and re-apply your change.", current=str(doc.modified))
    before = _snapshot(doc)
    for key, v in values.items():
        if key == "rate_limits":
            doc.set("rate_limits", [{"bucket": str(r.get("bucket", "")).strip(), "max_requests": int(r.get("max_requests") or 0),
                                     "window_seconds": int(r.get("window_seconds") or 60)} for r in v])
            if any(not r.bucket or r.max_requests <= 0 or r.window_seconds <= 0 for r in doc.rate_limits):
                throw(TCValidationError, "Each rate limit needs a bucket, a positive request count and a positive window.", field="rate_limits")
        elif key == "import_profile_json":
            doc.import_profile_json = v
        else:
            doc.set(key, None if v in ("", None) else v)
    doc.flags.ignore_permissions = True  # role already checked by _admin()
    doc.save()
    after = _snapshot(doc)
    changed = {k for k in after if after[k] != before[k]}
    audit("settings.update", "TC Settings", "TC Settings", before={k: before[k] for k in changed}, after={k: after[k] for k in changed})
    frappe.clear_document_cache("TC Settings", "TC Settings")
    return {"modified": str(doc.modified), "changed": sorted(changed)}


@endpoint(("POST",), bucket="settings")
def reset(keys, expected_modified):
    """Restore selected settings to the shipped baseline."""
    _admin()
    base = {**config.baseline()["settings"], "rate_limits": config.baseline()["rate_limits"],
            "import_profile_json": json.dumps(config.baseline()["import_profile"], indent=1)}
    keys = parse_json(keys, "keys", [])
    if not keys or set(keys) - set(base):
        throw(TCValidationError, "Choose valid settings to reset.", field="keys")
    return update({k: base[k] for k in keys}, expected_modified)


@endpoint(("POST",), bucket="settings")
def save_priority(priority_name, rank, is_active=1, is_default=0, name=None):
    """Create or edit a priority. Names are permanent (tickets reference them); deactivate instead of deleting."""
    _admin()
    if name:
        if not frappe.db.exists("TC Priority", name):
            throw(TCNotFound, "Priority not found.")
        doc = frappe.get_doc("TC Priority", name)
        before = {"rank": doc.rank, "is_active": doc.is_active, "is_default": doc.is_default}
        if priority_name != doc.priority_name:
            throw(TCValidationError, "A priority's name cannot be changed because tickets refer to it. Add a new one and deactivate this one.", field="priority_name")
    else:
        priority_name = (priority_name or "").strip()
        if not priority_name:
            throw(TCValidationError, "A name is required.", field="priority_name")
        doc = frappe.get_doc({"doctype": "TC Priority", "priority_name": priority_name})
        before = None
    keeps_default = frappe.db.exists("TC Priority", {"is_default": 1, "is_active": 1, "name": ["!=", doc.name or ""]})
    if not (keeps_default or (int(is_default or 0) and int(is_active or 0))):
        throw(TCValidationError, "There must always be one active default priority. Make another one the default first.", field="is_default")
    if int(is_default or 0):  # moving the default: clear the previous one in the same save
        frappe.db.set_value("TC Priority", {"is_default": 1, "name": ["!=", doc.name or ""]}, "is_default", 0)
    doc.rank, doc.is_active, doc.is_default = int(rank), int(is_active or 0), int(is_default or 0)
    doc.flags.ignore_permissions = True
    doc.save()
    audit("priority.save", "TC Priority", doc.name, before=before, after={"rank": doc.rank, "is_active": doc.is_active, "is_default": doc.is_default})
    return {"name": doc.name}
