import frappe
from frappe.model.document import Document

from tesseract_central.utils.common import TCValidationError, throw
from tesseract_central.utils.validators import overlap_clause, validate_interval


class TCUnitMembership(Document):
    def validate(self):
        validate_interval(self)
        if self.allocation_percent is not None and not (0 <= float(self.allocation_percent) <= 100):
            throw(TCValidationError, "Allocation must be between 0 and 100.", field="allocation_percent")
        if self.state in ("Proposed", "Active"):
            clause, params = overlap_clause(self)
            params.update(person=self.person, scope=self.unit_scope, name=self.name or "")
            if frappe.db.sql(
                f"select name from `tabTC Unit Membership` where person=%(person)s and unit_scope=%(scope)s and name != %(name)s "
                f"and state in ('Proposed','Active') and {clause} limit 1",
                params,
            ):
                throw(TCValidationError, "An overlapping unit membership already exists.", field="unit_scope")
