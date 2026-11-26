import frappe
from frappe.model.document import Document

from tesseract_central.tc_ticketing.schema import validate_schema_definition
from tesseract_central.utils.common import TCValidationError, throw


class TCTicketTypeVersion(Document):
    """Versioned dynamic-field schema. Published versions are immutable; tickets keep theirs."""

    def validate(self):
        self.version_key = f"{self.ticket_type}|{self.version}"
        before = self.get_doc_before_save()
        if before and before.status == "Published" and self.status != "Retired":
            throw(TCValidationError, "Published ticket type versions are immutable. Create a new version.", field="status")
        if self.status == "Published" and frappe.db.get_value("TC Workflow", self.workflow, "status") != "Published":
            throw(TCValidationError, "The pinned workflow must be Published.", field="workflow")
        validate_schema_definition(self)

    def on_update(self):
        if self.status == "Published":
            current = frappe.db.get_value("TC Ticket Type", self.ticket_type, "current_version") or 0
            if self.version > current:
                frappe.db.set_value("TC Ticket Type", self.ticket_type, "current_version", self.version)

    def on_trash(self):
        if self.status == "Published":
            throw(TCValidationError, "Published versions cannot be deleted; retire them instead.")
