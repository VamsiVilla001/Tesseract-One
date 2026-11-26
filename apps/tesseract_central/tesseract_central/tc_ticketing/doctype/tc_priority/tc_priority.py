import frappe
from frappe.model.document import Document

from tesseract_central.utils.common import TCValidationError, throw


class TCPriority(Document):
    """Priority levels are data: add, rename the label set, or reorder without code changes."""

    def validate(self):
        if self.is_default and frappe.db.exists("TC Priority", {"is_default": 1, "name": ["!=", self.name]}):
            throw(TCValidationError, "Only one priority can be the default.", field="is_default")
        if self.is_default and not self.is_active:
            throw(TCValidationError, "The default priority must be active.", field="is_active")
