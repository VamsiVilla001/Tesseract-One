import frappe
from frappe.model.document import Document

from tesseract_central.utils.common import TCValidationError, throw
from tesseract_central.utils.validators import validate_interval


class TCClientMembership(Document):
    """External access is separate from employee membership and limited to explicit project scope."""

    def validate(self):
        validate_interval(self)
        if self.all_projects and self.client_role != "Client Admin":
            throw(TCValidationError, "Only a client admin can be scoped to all projects.", field="all_projects")
        for row in self.projects:
            owner = frappe.db.get_value("TC Project", row.project, "external_organisation")
            if owner != self.external_organisation:
                throw(TCValidationError, f"Project {row.project} does not belong to this client.", field="projects")
        if not self.granted_by:
            self.granted_by = frappe.session.user
