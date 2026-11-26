from frappe.model.document import Document

from tesseract_central.utils.common import forbid_delete, require_service_write


class TCTicketSLAInstance(Document):
    """Writes are accepted only from the ticketing service."""

    def validate(self):
        require_service_write(self)

    def on_trash(self):
        forbid_delete(self)
