import frappe
from frappe.model.document import Document

from tesseract_central.utils.common import TCValidationError, throw
from tesseract_central.utils.validators import validate_interval


class TCProjectMembership(Document):
    def validate(self):
        validate_interval(self)
        if self.state == "Active" and frappe.db.exists(
            "TC Project Membership",
            {"project": self.project, "person": self.person, "project_role": self.project_role, "state": "Active", "name": ["!=", self.name or ""]},
        ):
            throw(TCValidationError, "This person already holds that role on the project.", field="project_role")
