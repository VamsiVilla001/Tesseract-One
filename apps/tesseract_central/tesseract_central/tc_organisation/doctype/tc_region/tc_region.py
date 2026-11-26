from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from frappe.model.document import Document

from tesseract_central.utils.common import TCValidationError, throw
from tesseract_central.utils.validators import assert_no_cycle


class TCRegion(Document):
    def validate(self):
        try:
            ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError, TypeError):
            throw(TCValidationError, f"'{self.timezone}' is not a valid IANA timezone.", field="timezone")
        assert_no_cycle(self, "parent_region", "parent region")
