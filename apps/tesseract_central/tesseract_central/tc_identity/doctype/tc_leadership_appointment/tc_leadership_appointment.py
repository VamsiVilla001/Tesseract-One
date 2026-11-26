from frappe.model.document import Document

from tesseract_central.utils.common import TCValidationError, throw
from tesseract_central.utils.validators import validate_interval


class TCLeadershipAppointment(Document):
    """HOD / lead is a *scoped appointment*, never a global flag that grants access."""

    def validate(self):
        validate_interval(self)
        if self.target_type == "Organisation":
            self.unit_scope = None
            if not self.organisation:
                throw(TCValidationError, "Select the organisation for this appointment.", field="organisation")
        else:
            self.organisation = None
            if not self.unit_scope:
                throw(TCValidationError, "Select the unit scope for this appointment.", field="unit_scope")
