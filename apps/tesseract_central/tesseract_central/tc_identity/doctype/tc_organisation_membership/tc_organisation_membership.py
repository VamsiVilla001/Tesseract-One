import frappe
from frappe.model.document import Document

from tesseract_central.utils.common import TCValidationError, throw
from tesseract_central.utils.validators import overlap_clause, validate_interval


class TCOrganisationMembership(Document):
    def validate(self):
        validate_interval(self)
        if self.state == "Active":
            if not (self.evidence or "").strip():
                throw(TCValidationError, "Evidence is required to activate a membership.", field="evidence")
            if not self.confirmed_by:
                self.confirmed_by = frappe.session.user
        if self.state in ("Proposed", "Active"):
            self._reject_overlaps()

    def _reject_overlaps(self):
        clause, params = overlap_clause(self)
        params.update(person=self.person, name=self.name or "", org=self.organisation)
        dup = frappe.db.sql(
            f"select name from `tabTC Organisation Membership` where person=%(person)s and organisation=%(org)s "
            f"and name != %(name)s and state in ('Proposed','Active') and {clause} limit 1",
            params,
        )
        if dup:
            throw(TCValidationError, "An overlapping membership already exists for this person and organisation.", field="organisation")
        if self.membership_type == "Primary" and self.state == "Active":
            other = frappe.db.sql(
                f"select name from `tabTC Organisation Membership` where person=%(person)s and name != %(name)s "
                f"and state = 'Active' and membership_type = 'Primary' and {clause} limit 1",
                params,
            )
            if other:
                throw(TCValidationError, "This person already has an active primary membership in that period.", field="membership_type")
