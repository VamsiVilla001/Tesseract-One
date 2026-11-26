from frappe.model.document import Document

from tesseract_central.utils.validators import assert_no_cycle


class TCOrganisationUnit(Document):
    """Recursive department / team / sub-team. Labels are stored exactly as supplied."""

    def validate(self):
        self.unit_label = (self.unit_label or "").strip()
        assert_no_cycle(self, "parent_unit", "parent unit")
