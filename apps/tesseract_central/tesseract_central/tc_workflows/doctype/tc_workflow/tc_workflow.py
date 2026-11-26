import frappe
from frappe.model.document import Document

from tesseract_central.tc_workflows.engine import validate_definition
from tesseract_central.utils.common import TCValidationError, throw


class TCWorkflow(Document):
    """Versioned workflow definition. Published versions are immutable; tickets pin a version."""

    def validate(self):
        self.workflow_key = f"{self.workflow_code}|{self.version}"
        before = self.get_doc_before_save()
        if before and before.status == "Published":
            if self.status == "Published" or self.status == "Draft":
                throw(TCValidationError, "Published workflow versions are immutable. Create a new version.", field="status")
        validate_definition(self)

    def on_trash(self):
        if self.status == "Published":
            throw(TCValidationError, "Published workflows cannot be deleted; retire them instead.")
