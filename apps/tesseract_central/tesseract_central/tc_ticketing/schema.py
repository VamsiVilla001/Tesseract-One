"""Typed, server-validated dynamic ticket fields. No user-supplied code is ever evaluated."""
from __future__ import annotations

import json
import re
from datetime import date, datetime

import frappe

from tesseract_central.utils import config
from tesseract_central.utils.common import TCValidationError, throw

FIELD_TYPES = {"Text", "Number", "Date", "Choice", "Reference", "Attachment"}
_KEY = re.compile(r"^[a-z][a-z0-9_]{0,48}$")


def validate_schema_definition(doc):
    seen = set()
    for f in doc.fields:
        if not _KEY.match(f.field_key or ""):
            throw(TCValidationError, f"Field key '{f.field_key}' must be lowercase letters, digits and underscores.", field="fields")
        if f.field_key in seen:
            throw(TCValidationError, f"Duplicate field key '{f.field_key}'.", field="fields")
        seen.add(f.field_key)
        if f.field_type not in FIELD_TYPES:
            throw(TCValidationError, f"Unsupported field type '{f.field_type}'.", field="fields")
        if f.field_type == "Choice" and not [c for c in (f.choices or "").splitlines() if c.strip()]:
            throw(TCValidationError, f"Choice field '{f.field_key}' needs at least one choice.", field="fields")
        if f.field_type == "Reference" and not frappe.db.exists("DocType", (f.choices or "").strip()):
            throw(TCValidationError, f"Reference field '{f.field_key}' needs a valid target DocType in choices.", field="fields")


def validate_custom_fields(version_doc, raw) -> dict:
    """Validate a payload against a *published* schema version; returns the cleaned dict."""
    if raw in (None, "", {}):
        data = {}
    elif isinstance(raw, str):
        if len(raw) > config.get_int("max_custom_json_kb") * 1024:
            throw(TCValidationError, "Custom field data is too large.", field="custom_fields")
        try:
            data = json.loads(raw)
        except ValueError:
            throw(TCValidationError, "Custom fields must be valid JSON.", field="custom_fields")
    else:
        data = dict(raw)
    if not isinstance(data, dict):
        throw(TCValidationError, "Custom fields must be an object.", field="custom_fields")

    defs = {f.field_key: f for f in version_doc.fields}
    unknown = set(data) - set(defs)
    if unknown:
        throw(TCValidationError, f"Unknown fields for this ticket type: {', '.join(sorted(unknown))}.", field="custom_fields")
    out = {}
    for key, f in defs.items():
        v = data.get(key)
        if v in (None, ""):
            if f.is_required:
                throw(TCValidationError, f"'{f.field_label}' is required.", field=key)
            continue
        if f.field_type == "Text":
            v = str(v)
            if len(v) > config.get_int("max_field_text_chars"):
                throw(TCValidationError, f"'{f.field_label}' is too long.", field=key)
        elif f.field_type == "Number":
            try:
                v = float(v)
            except (TypeError, ValueError):
                throw(TCValidationError, f"'{f.field_label}' must be a number.", field=key)
        elif f.field_type == "Date":
            try:
                v = (v if isinstance(v, (date, datetime)) else datetime.strptime(str(v)[:10], "%Y-%m-%d")).strftime("%Y-%m-%d")
            except ValueError:
                throw(TCValidationError, f"'{f.field_label}' must be a date (YYYY-MM-DD).", field=key)
        elif f.field_type == "Choice":
            choices = [c.strip() for c in (f.choices or "").splitlines() if c.strip()]
            if str(v) not in choices:
                throw(TCValidationError, f"'{f.field_label}' must be one of: {', '.join(choices)}.", field=key)
            v = str(v)
        elif f.field_type in ("Reference", "Attachment"):
            v = str(v)[:240]
        out[key] = v
    return out
