import json

import frappe
from frappe.model.document import Document

from tesseract_central.utils.common import TCValidationError, throw

POSITIVE = (
    "max_attachment_mb", "count_cap", "default_page_size", "max_page_size", "export_max_rows", "max_description_chars", "max_body_chars",
    "max_reason_chars", "max_field_text_chars", "max_custom_json_kb", "idempotency_retention_days", "outbox_delivered_days", "outbox_dead_days",
    "retention_batch", "outbox_max_attempts", "outbox_batch", "sweep_batch", "default_rate_limit", "default_rate_window_seconds",
    "import_max_rows", "import_max_mb",
)
# Types that can execute in a browser or on a desktop are never allowed, whatever is configured.
NEVER_ALLOWED = {"exe", "dll", "bat", "cmd", "com", "msi", "scr", "ps1", "vbs", "js", "jar", "sh", "html", "htm", "svg", "xhtml", "php", "py"}


class TCSettings(Document):
    """Operational limits and lists. Empty values fall back to the shipped baseline (seed/baseline/settings.json)."""

    def validate(self):
        for field in POSITIVE:
            v = self.get(field)
            if v is not None and int(v) < 0:
                throw(TCValidationError, f"{self.meta.get_label(field)} cannot be negative.", field=field)
        exts = {e.strip().lower().lstrip(".") for e in (self.allowed_extensions or "").split(",") if e.strip()}
        blocked = sorted(exts & NEVER_ALLOWED)
        if blocked:
            throw(TCValidationError, f"These file types can never be allowed: {', '.join(blocked)}.", field="allowed_extensions")
        if self.default_page_size and self.max_page_size and int(self.default_page_size) > int(self.max_page_size):
            throw(TCValidationError, "Default page size cannot exceed the maximum page size.", field="default_page_size")
        if self.import_profile_json:
            try:
                profile = json.loads(self.import_profile_json)
            except ValueError:
                throw(TCValidationError, "Import profile must be valid JSON.", field="import_profile_json")
            for key in ("sheets", "name_columns", "handle_columns", "base_columns", "match_status", "truthy"):
                if key not in profile:
                    throw(TCValidationError, f"Import profile is missing '{key}'.", field="import_profile_json")
        buckets = [r.bucket for r in self.rate_limits]
        if len(buckets) != len(set(buckets)):
            throw(TCValidationError, "Each rate-limit bucket can be listed once.", field="rate_limits")

    def on_update(self):
        frappe.clear_document_cache("TC Settings", "TC Settings")
