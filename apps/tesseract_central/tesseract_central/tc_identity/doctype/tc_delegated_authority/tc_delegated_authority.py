from frappe.model.document import Document

from tesseract_central.utils.common import TCValidationError, throw
from tesseract_central.utils.validators import validate_interval


class TCDelegatedAuthority(Document):
    def validate(self):
        validate_interval(self)
        if self.principal == self.delegate:
            throw(TCValidationError, "Authority cannot be delegated to oneself.", field="delegate")
        if not (self.organisation or self.unit_scope):
            throw(TCValidationError, "A delegation must be scoped to an organisation or unit scope.", field="organisation")
