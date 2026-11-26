import frappe
from frappe.model.document import Document

from tesseract_central.utils.common import TCValidationError, throw


class TCUnitScope(Document):
    """A unit as it exists inside one organisation (and optionally one region). Shared departments
    have one scope per organisation, each with its own heads and members."""

    def validate(self):
        self.scope_key = f"{self.unit}|{self.organisation}|{self.region or ''}"
        if frappe.db.get_value("TC Organisation Unit", self.unit, "status") == "Archived":
            throw(TCValidationError, "Archived units cannot be scoped to an organisation.", field="unit")
