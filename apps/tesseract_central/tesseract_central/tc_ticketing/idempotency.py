"""Exactly-once semantics for retried client requests (create / comment / transition)."""
from __future__ import annotations

import hashlib
import json

import frappe

from tesseract_central.utils import config
from tesseract_central.utils.common import TCConflict, TCValidationError, service_write, throw

MAX_KEY = 100


def _hash(payload) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def run_idempotent(operation: str, request_key: str | None, payload: dict, fn):
    """Run `fn` at most once per (user, operation, request_key). Replays return the first result.

    The record is inserted *before* the work so a concurrent duplicate blocks on the unique
    index until the first request commits, then replays its result instead of re-executing.
    """
    if not request_key:
        return fn()
    if len(request_key) > MAX_KEY:
        throw(TCValidationError, f"request_key is too long (max {MAX_KEY}).", field="request_key")
    key = f"{frappe.session.user}|{operation}|{request_key}"
    digest = _hash(payload)

    def lookup():
        return frappe.db.get_value(
            "TC Idempotency Record", {"idem_key": key}, ["name", "payload_hash", "result_json"], as_dict=True
        )

    def replay(rec):
        if rec.payload_hash != digest:
            throw(TCConflict, "This request_key was already used with different input.", request_key=request_key)
        return json.loads(rec.result_json) if rec.result_json else {}

    rec = lookup()
    if rec:
        return replay(rec)
    try:
        with service_write():
            doc = frappe.get_doc(
                {
                    "doctype": "TC Idempotency Record",
                    "idem_key": key,
                    "operation": operation,
                    "payload_hash": digest,
                    "actor_user": frappe.session.user,
                    "expires_at": frappe.utils.add_to_date(frappe.utils.now_datetime(), days=config.get_int("idempotency_retention_days")),
                }
            ).insert(ignore_permissions=True)
    except (frappe.DuplicateEntryError, frappe.UniqueValidationError):
        frappe.db.rollback()
        rec = lookup()
        if rec:
            return replay(rec)
        raise
    result = fn()
    frappe.db.set_value("TC Idempotency Record", doc.name, "result_json", json.dumps(result, default=str), update_modified=False)
    return result
