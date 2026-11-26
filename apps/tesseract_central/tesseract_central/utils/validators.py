"""Reusable validation primitives for TC DocTypes."""
from __future__ import annotations

import frappe
from frappe.utils import getdate

from tesseract_central.utils.common import TCValidationError, throw


def validate_interval(doc, start="valid_from", end="valid_to"):
    if doc.get(start) and doc.get(end) and getdate(doc.get(end)) < getdate(doc.get(start)):
        throw(TCValidationError, f"{end.replace('_', ' ').title()} cannot be before {start.replace('_', ' ')}.", field=end)


def overlap_clause(doc, start="valid_from", end="valid_to") -> tuple[str, dict]:
    """SQL (over unqualified columns) matching rows whose interval overlaps `doc`'s interval."""
    return (
        f"(%(_to)s is null or {start} is null or {start} <= %(_to)s) and "
        f"(%(_from)s is null or {end} is null or {end} >= %(_from)s)",
        {"_from": doc.get(start), "_to": doc.get(end)},
    )


def assert_no_cycle(doc, parent_field: str, label: str | None = None):
    """Reject self-parenting and loops in a single-parent tree stored on `doc.doctype`."""
    parent = doc.get(parent_field)
    if not parent:
        return
    label = label or parent_field.replace("_", " ")
    if parent == doc.name:
        throw(TCValidationError, f"A record cannot be its own {label}.", field=parent_field)
    seen, cur = {doc.name}, parent
    while cur:
        if cur in seen:
            throw(TCValidationError, f"Setting this {label} would create a loop.", field=parent_field)
        seen.add(cur)
        cur = frappe.db.get_value(doc.doctype, cur, parent_field)


def require(doc, fieldname, message=None):
    if not doc.get(fieldname):
        throw(TCValidationError, message or f"{fieldname.replace('_', ' ').title()} is required.", field=fieldname)


def one_of(value, allowed, name):
    if value not in allowed:
        throw(TCValidationError, f"{name} must be one of: {', '.join(sorted(allowed))}.", field=name)
