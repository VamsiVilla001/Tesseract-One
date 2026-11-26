import frappe
from frappe.model.document import Document

from tesseract_central.utils.common import TCValidationError, throw


class TCPerson(Document):
    """One verified identity. Multiple scoped memberships hang off it; legal employment is separate."""

    def validate(self):
        self.full_name = " ".join((self.full_name or "").split())
        self.source_key = f"{self.source_system}|{self.external_id}" if self.source_system and self.external_id else None
        if self.status == "Active":
            if self.identity_state != "Verified":
                throw(TCValidationError, "Only verified identities can be Active.", field="status")
            if not self.user:
                throw(TCValidationError, "An Active person needs a linked, verified user account.", field="user")
        if self.status in ("Inactive", "Quarantined") and self.identity_state == "Verified" and self.status == "Quarantined":
            throw(TCValidationError, "Quarantined records must remain unverified.", field="status")
        if self.user and frappe.db.exists("TC Person", {"user": self.user, "name": ["!=", self.name]}):
            throw(TCValidationError, "That user account is already linked to another person.", field="user")
