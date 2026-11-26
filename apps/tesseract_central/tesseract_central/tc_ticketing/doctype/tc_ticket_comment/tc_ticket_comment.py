import frappe
from frappe.model.document import Document

from tesseract_central.utils.common import forbid_delete, require_service_write


class TCTicketComment(Document):
    """Append-only: rows are never updated or deleted at application level."""

    def validate(self):
        if not self.is_new():
            frappe.throw("TicketComment records are append-only.", frappe.PermissionError)
        require_service_write(self)

    def on_trash(self):
        forbid_delete(self)
