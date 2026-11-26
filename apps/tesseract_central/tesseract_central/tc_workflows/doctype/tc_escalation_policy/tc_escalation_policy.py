from frappe.model.document import Document

from tesseract_central.tc_workflows import sla_config
from tesseract_central.utils.common import TCValidationError, throw


class TCEscalationPolicy(Document):
    """Versioned configuration: published versions are immutable (create a new version instead)."""

    def validate(self):
        self.policy_key = f"{self.policy_code}|{self.version}"
        before = self.get_doc_before_save()
        if before and before.status == "Published" and self.status != "Retired":
            throw(TCValidationError, "Published versions are immutable. Create a new version.", field="status")
        sla_config.validate_escalation_policy(self)

    def on_trash(self):
        if self.status == "Published":
            throw(TCValidationError, "Published versions cannot be deleted; retire them instead.")
