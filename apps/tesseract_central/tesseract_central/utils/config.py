"""Runtime configuration. Values live in the TC Settings record (editable by administrators);
an empty value falls back to the shipped baseline file, which is data, not code."""
from __future__ import annotations

import json
import os

import frappe

_BASELINE = None


def baseline() -> dict:
    global _BASELINE
    if _BASELINE is None:
        path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "seed", "baseline", "settings.json")
        with open(path, encoding="utf-8") as fh:
            _BASELINE = json.load(fh)
    return _BASELINE


def _doc():
    try:
        return frappe.get_cached_doc("TC Settings")
    except Exception:  # before the first migrate
        return None


def get(key: str):
    doc = _doc()
    value = doc.get(key) if doc else None
    return value if value not in (None, "", 0) else baseline()["settings"].get(key)


def get_int(key: str) -> int:
    return int(get(key) or 0)


def allowed_extensions() -> set:
    return {e.strip().lower().lstrip(".") for e in str(get("allowed_extensions") or "").split(",") if e.strip()}


def rate_limit(bucket: str) -> tuple[int, int]:
    doc = _doc()
    rows = doc.rate_limits if doc and doc.rate_limits else baseline()["rate_limits"]
    for r in rows:
        if (r.get("bucket") if isinstance(r, dict) else r.bucket) == bucket:
            g = r.get if isinstance(r, dict) else r.get
            return int(g("max_requests")), int(g("window_seconds") or 60)
    return get_int("default_rate_limit"), get_int("default_rate_window_seconds")


def import_profile() -> dict:
    doc = _doc()
    if doc and doc.import_profile_json:
        return json.loads(doc.import_profile_json)
    return baseline()["import_profile"]


def default_priority():
    return frappe.db.get_value("TC Priority", {"is_default": 1, "is_active": 1}, "name")
