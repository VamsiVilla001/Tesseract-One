import frappe
from frappe.model.document import Document

from tesseract_central.utils.common import TCValidationError, throw
from tesseract_central.utils.validators import overlap_clause, validate_interval


class TCReportingRelationship(Document):
    """Reporting is never inferred from title or department. Primary chains must stay acyclic."""

    def validate(self):
        validate_interval(self)
        if self.person == self.manager:
            throw(TCValidationError, "A person cannot report to themselves.", field="manager")
        if self.state == "Ended":
            return
        if self.relationship_type == "Primary":
            self._no_primary_cycle()
            clause, params = overlap_clause(self)
            params.update(person=self.person, org=self.organisation or "", name=self.name or "")
            if frappe.db.sql(
                f"select name from `tabTC Reporting Relationship` where person=%(person)s and name != %(name)s "
                f"and relationship_type='Primary' and state in ('Proposed','Active') and ifnull(organisation,'')=%(org)s and {clause} limit 1",
                params,
            ):
                throw(TCValidationError, "This person already has a primary manager in that scope and period.", field="manager")

    def _no_primary_cycle(self):
        cur, seen = self.manager, {self.person}
        while cur:
            if cur in seen:
                throw(TCValidationError, "This relationship would create a reporting loop.", field="manager")
            seen.add(cur)
            cur = frappe.db.get_value(
                "TC Reporting Relationship",
                {"person": cur, "relationship_type": "Primary", "state": ["in", ["Proposed", "Active"]], "name": ["!=", self.name or ""]},
                "manager",
            )
