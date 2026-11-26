from frappe.model.document import Document

from tesseract_central.utils.common import forbid_delete, require_service_write


class TCTicketRelationship(Document):
    """Writes are accepted only from the ticketing service (see utils.common.service_write)."""

    def validate(self):
        require_service_write(self)

    def on_trash(self):
        forbid_delete(self)
