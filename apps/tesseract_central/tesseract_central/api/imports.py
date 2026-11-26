"""Administrator-only workbook import API (stage -> preview -> confirm)."""
from __future__ import annotations

import frappe

from tesseract_central.api._base import endpoint, parse_json
from tesseract_central.tc_admin import imports
from tesseract_central.utils.common import TCForbidden, TCValidationError, throw


def _read_private_file(file_url: str) -> tuple[bytes, str]:
    name = frappe.db.get_value("File", {"file_url": file_url, "is_private": 1}, "name")
    if not name:
        throw(TCValidationError, "Upload the workbook as a private file first.", field="file_url")
    f = frappe.get_doc("File", name)
    if f.owner != frappe.session.user:
        throw(TCForbidden, "You can only import files you uploaded.")
    return f.get_content(), f.file_name


@endpoint(("POST",), bucket="import")
def stage(file_url, sheet=None):
    content, filename = _read_private_file(file_url)
    return imports.stage_workbook(content if isinstance(content, bytes) else content.encode(), filename, sheet)


@endpoint(bucket="import")
def preview(batch):
    return imports.preview(batch)


@endpoint(("POST",), bucket="import")
def confirm(batch, channel_org_map=None):
    return imports.confirm(batch, parse_json(channel_org_map, "channel_org_map", {}))


@endpoint(("POST",), bucket="import")
def reject_row(row, reason):
    imports.reject_row(row, reason)
    return {"ok": True}
