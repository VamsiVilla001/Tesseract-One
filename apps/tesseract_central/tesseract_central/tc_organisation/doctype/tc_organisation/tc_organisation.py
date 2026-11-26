import frappe
from frappe.model.document import Document

from tesseract_central.utils.common import TCValidationError, throw
from tesseract_central.utils.validators import assert_no_cycle


class TCOrganisation(Document):
    def validate(self):
        if self.org_type == "Group" and self.parent_organisation:
            throw(TCValidationError, "A group (root) organisation cannot have a parent.", field="parent_organisation")
        assert_no_cycle(self, "parent_organisation", "parent organisation")
        if self.parent_organisation and not frappe.db.get_value("TC Organisation", self.parent_organisation, "is_active"):
            throw(TCValidationError, "The parent organisation is inactive.", field="parent_organisation")
