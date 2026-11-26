"""Secure ticket attachments.

 - files are always private Frappe Files; downloads go through scope-checked endpoints
 - Internal files never reach clients; External ones only on tickets published to the client
 - a new upload can supersede an earlier one: versions are kept, never overwritten
 - type allow-list + content sniffing + size cap; executables are rejected whatever their name
"""
from __future__ import annotations

import hashlib
import mimetypes
import os
import re

import frappe

from tesseract_central.permissions import access
from tesseract_central.tc_ticketing import events
from tesseract_central.utils import config
from tesseract_central.utils.common import (
    TCForbidden,
    TCInvalidTransition,
    TCNotFound,
    TCValidationError,
    service_write,
    throw,
)

MAGIC = {"pdf": (b"%PDF",), "png": (b"\x89PNG",), "jpg": (b"\xff\xd8",), "jpeg": (b"\xff\xd8",), "gif": (b"GIF8",),
         "zip": (b"PK",), "xlsx": (b"PK",), "docx": (b"PK",), "pptx": (b"PK",)}
EXECUTABLE = (b"MZ", b"\x7fELF", b"#!", b"\xca\xfe\xba\xbe", b"\xcf\xfa\xed\xfe")
TERMINAL = ("Closed", "Cancelled", "Rejected", "Duplicate")


def max_bytes() -> int:
    return config.get_int("max_attachment_mb") * 1024 * 1024


def _clean_name(name: str) -> str:
    name = os.path.basename((name or "").replace("\\", "/")).strip()
    name = re.sub(r"[^\w.\- ()]", "_", name)[:140]
    if not name or name.startswith(".") or "." not in name:
        throw(TCValidationError, "A file name with an extension is required.", field="file_name")
    return name


def _validate(name: str, content: bytes):
    if not content:
        throw(TCValidationError, "The file is empty.", field="file")
    if len(content) > max_bytes():
        throw(TCValidationError, f"The file is larger than {max_bytes() // (1024 * 1024)} MB.", field="file")
    ext = name.rsplit(".", 1)[-1].lower()
    if ext not in config.allowed_extensions():
        throw(TCValidationError, f"Files of type .{ext} are not allowed.", field="file")
    if content[:4].startswith(EXECUTABLE) or content[:2] in EXECUTABLE:
        throw(TCValidationError, "Executable content is not allowed.", field="file")
    if ext in MAGIC and not content.startswith(MAGIC[ext]):
        throw(TCValidationError, f"The content does not look like a .{ext} file.", field="file")


def add(ticket: str, file_name: str, content: bytes, visibility: str = "Internal", supersedes: str | None = None) -> dict:
    from tesseract_central.tc_ticketing import service

    ctx = service._ctx()
    service._visible(ctx, ticket)
    if visibility not in ("Internal", "External"):
        throw(TCValidationError, "Visibility must be Internal or External.", field="visibility")
    name = _clean_name(file_name)
    _validate(name, content)
    doc = service._lock(ticket)
    if doc.state_group in TERMINAL:
        throw(TCInvalidTransition, "This ticket is closed and read-only.", ticket=ticket)
    kinds = service.actor_kinds(ctx, doc)
    contributor = frappe.db.exists("TC Ticket Participant", {"ticket": ticket, "person": ctx.person, "state": "Active", "participant_role": "Contributor"})
    if not (kinds or contributor):
        throw(TCForbidden, "Viewing a ticket does not allow attaching files to it.", ticket=ticket)
    if visibility == "External" and not doc.client_visible:
        throw(TCValidationError, "External files are only possible on tickets published to the client.", field="visibility")
    return _store(doc, ctx.person, name, content, visibility, supersedes)


def _store(doc, person, name, content, visibility, supersedes):
    version = 1
    if supersedes:
        old = frappe.db.get_value("TC Ticket Attachment", supersedes, ["ticket", "version_no", "is_current", "visibility"], as_dict=True)
        if not old or old.ticket != doc.name or not old.is_current:
            throw(TCValidationError, "Only the current version of a file on this ticket can be superseded.", field="supersedes")
        version = int(old.version_no or 1) + 1
    with service_write():
        f = frappe.get_doc(
            {"doctype": "File", "file_name": name, "content": content, "is_private": 1, "attached_to_doctype": "TC Ticket", "attached_to_name": doc.name}
        )
        f.flags.ignore_permissions = True
        try:
            f.insert()
        except frappe.ValidationError:
            raise
        except Exception:
            # the framework inspects some formats (e.g. PDF); unreadable content is a user error, not a server error
            throw(TCValidationError, "The file could not be read; it may be corrupt.", field="file")
        # the uploader must not keep owner-based access to the raw file if they later lose ticket access
        frappe.db.set_value("File", f.name, "owner", "Administrator", update_modified=False)
        if supersedes:
            frappe.db.set_value("TC Ticket Attachment", supersedes, "is_current", 0, update_modified=False)
        att = frappe.get_doc(
            {
                "doctype": "TC Ticket Attachment", "ticket": doc.name, "file": f.name, "file_name": name, "visibility": visibility,
                "version_no": version, "supersedes": supersedes, "is_current": 1, "uploaded_by": person, "size_bytes": len(content),
                "content_type": mimetypes.guess_type(name)[0] or "application/octet-stream", "checksum": hashlib.sha256(content).hexdigest(),
            }
        ).insert(ignore_permissions=True)
    events.append_event(doc, "attachment_added", person, payload={"attachment": att.name, "visibility": visibility, "version": version})
    return {"ticket": doc.name, "attachment": att.name, "version_no": version}


def listing(ticket: str, external_only: bool = False) -> list[dict]:
    cond = " and a.visibility = 'External'" if external_only else ""
    rows = frappe.db.sql(
        f"""select a.name, a.file_name, a.visibility, a.version_no, a.is_current, a.size_bytes, a.content_type, a.creation,
                   a.supersedes, a.uploaded_by, p.full_name as uploaded_by_name
            from `tabTC Ticket Attachment` a left join `tabTC Person` p on p.name = a.uploaded_by
            where a.ticket = %s{cond} order by a.creation""",
        ticket,
        as_dict=True,
    )
    if external_only:
        for r in rows:
            r.pop("uploaded_by", None)
            r.pop("uploaded_by_name", None)
    return rows


def read(attachment: str, client: bool = False):
    """-> (file_name, bytes, content_type) after a scope check. Missing == not visible (404)."""
    a = frappe.db.get_value("TC Ticket Attachment", attachment, ["ticket", "file", "file_name", "visibility", "content_type"], as_dict=True)
    ctx = access.get_context()
    ok = False
    if a and client:
        ok = a.visibility == "External" and access.can_view_ticket_as_client(ctx, a.ticket) and bool(frappe.db.get_value("TC Ticket", a.ticket, "client_visible"))
    elif a:
        ok = access.can_view_ticket(ctx, a.ticket)
    if not ok:
        throw(TCNotFound, "File not found.")
    content = frappe.get_doc("File", a.file).get_content()
    return a.file_name, content.encode() if isinstance(content, str) else content, a.content_type
