import frappe
from frappe.model.document import Document

from tesseract_central.utils.common import forbid_delete, require_service_write


class TCAuditEvent(Document):
    """Append-only: rows are never updated or deleted at application level."""

    def validate(self):
        if not self.is_new():
            frappe.throw("AuditEvent records are append-only.", frappe.PermissionError)
        if not self.flags.get('tc_audit_write'):
            frappe.throw('Audit events are written by the system only.', frappe.PermissionError)

    def on_trash(self):
        forbid_delete(self)
