from frappe.model.document import Document

from tesseract_central.utils.common import TCValidationError, throw
from tesseract_central.utils.validators import validate_interval


class TCProject(Document):
    def validate(self):
        validate_interval(self, "start_date", "end_date")
