import frappe
from frappe.model.document import Document

from tesseract_central.permissions import roles as R
from tesseract_central.utils.common import TCValidationError, throw
from tesseract_central.utils.validators import validate_interval

_SCOPE_FIELD = {
    "Organisation": "organisation",
    "Unit Scope": "unit_scope",
    "Project": "project",
    "External Organisation": "external_organisation",
    "Case": "case_ticket",
}


class TCRoleGrant(Document):
    """Scoped capability: person x role x (org | unit | project | client | case) x dates."""

    def validate(self):
        validate_interval(self)
        if self.role not in R.GRANTABLE_ROLES:
            throw(TCValidationError, f"Only these roles can be granted by scope: {', '.join(R.GRANTABLE_ROLES)}.", field="role")
        if self.scope_type == "Global":
            if self.role == R.ROLE_CASE_HANDLER:
                throw(TCValidationError, "Case handlers must be scoped to a specific case.", field="scope_type")
        else:
            wanted = _SCOPE_FIELD[self.scope_type]
            if not self.get(wanted):
                throw(TCValidationError, f"{wanted.replace('_', ' ').title()} is required for {self.scope_type} scope.", field=wanted)
            for other in set(_SCOPE_FIELD.values()) - {wanted}:
                self.set(other, None)
        if self.role == R.ROLE_CASE_HANDLER and self.scope_type != "Case":
            throw(TCValidationError, "Case handlers must be scoped to a specific case.", field="scope_type")
        if self.scope_type == "Case" and not frappe.db.exists("TC Ticket", self.case_ticket):
            throw(TCValidationError, "That case ticket does not exist.", field="case_ticket")
        if not self.granted_by:
            self.granted_by = frappe.session.user
