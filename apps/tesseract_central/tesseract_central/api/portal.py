"""Client portal API (read-only in this slice).

Clients get a *projection*, never the internal document: no internal comments, no owner /
assignee identities, no internal custom fields, no approvals, no events, no hidden relatives.
Unknown IDs and unauthorised IDs are indistinguishable (404).
"""
from __future__ import annotations

import frappe

from tesseract_central.api._base import endpoint
from tesseract_central.permissions import access
from tesseract_central.tc_workflows import engine
from tesseract_central.utils.common import TCForbidden, TCNotFound, clamp_page, throw
from frappe.utils import cint


def _client():
    ctx = access.get_context()
    if not ctx.is_client:
        throw(TCForbidden, "Client portal access is required.")
    return ctx


@endpoint(bucket="portal")
def list_tickets(page=1, limit=25, search=None):
    ctx = _client()
    where = access.client_scope_sql(ctx, "t")
    params = {"lim": clamp_page(limit), "off": (max(1, cint(page) or 1) - 1) * clamp_page(limit)}
    extra = ""
    if search and search.strip():
        params["q"] = "%" + search.strip()[:100].replace("%", "\\%").replace("_", "\\_") + "%"
        extra = " and t.subject like %(q)s"
    total = frappe.db.sql(f"select count(*) from `tabTC Ticket` t where {where}{extra}", params)[0][0]
    rows = frappe.db.sql(
        f"select t.name, t.subject, t.status, t.state_group, t.priority, t.current_due_at, t.creation, t.workflow, t.project "
        f"from `tabTC Ticket` t where {where}{extra} order by t.modified desc limit %(lim)s offset %(off)s",
        params, as_dict=True,
    )
    for r in rows:
        r["state_label"] = _label(r.pop("workflow"), r.status)
    return {"rows": rows, "total": total}


@endpoint(bucket="portal")
def get(ticket):
    ctx = _client()
    if not ticket or not access.can_view_ticket_as_client(ctx, ticket):
        throw(TCNotFound, "Ticket not found.", ticket=ticket)
    t = frappe.get_doc("TC Ticket", ticket)
    comments = frappe.db.sql(
        """select c.name, c.body, c.creation, c.author, if(c.author = %(me)s, 'You', 'Support team') as author_label
           from `tabTC Ticket Comment` c where c.ticket = %(t)s and c.visibility = 'External' order by c.creation""",
        {"t": ticket, "me": ctx.person}, as_dict=True,
    )
    for c in comments:
        c.pop("author", None)
    related = frappe.db.sql(
        f"""select t2.name, t2.subject, t2.state_group, r.relation_type from `tabTC Ticket Relationship` r
            join `tabTC Ticket` t2 on t2.name = if(r.ticket = %(t)s, r.related_ticket, r.ticket)
            where (r.ticket = %(t)s or r.related_ticket = %(t)s) and r.relation_type in ('parent_of','relates_to','derived_from')
              and {access.client_scope_sql(ctx, 't2')}""",
        {"t": ticket}, as_dict=True,
    )
    return {
        "name": t.name, "subject": t.subject, "description": t.description, "status": t.status, "state_group": t.state_group,
        "state_label": _label(t.workflow, t.status), "priority": t.priority, "due": t.current_due_at, "created": t.creation,
        "acceptance_criteria": t.acceptance_criteria, "comments": comments, "related": related,
        "attachments": _attachments(ticket), "version": t.version,
        "pending_decision": bool(frappe.db.exists(
            "TC Ticket Approval", {"ticket": ticket, "approver": ctx.person, "state": "Pending", "lifecycle_segment": t.lifecycle_segment})),
    }


def _attachments(ticket):
    from tesseract_central.tc_ticketing import attachments

    return [a for a in attachments.listing(ticket, external_only=True) if a.is_current]


def _label(workflow: str, state: str) -> str:
    wf = engine.load(workflow)
    return wf.states[state].label if state in wf.states else state


# ----------------------------------------------------------------------- write flows
@endpoint(bucket="portal")
def meta():
    """What a client may raise: their scoped projects and the portal-enabled request types."""
    ctx = _client()
    projects = []
    for cs in ctx.client_scopes:
        cond = {"external_organisation": cs.external_organisation, "status": ["in", ["Planned", "Active", "On Hold"]]}
        for p in frappe.db.get_all("TC Project", cond, ["name", "project_name"]):
            if cs.all_projects or p.name in cs.projects:
                projects.append(p)
    types = []
    for t in frappe.db.get_all("TC Ticket Type", {"is_active": 1, "current_version": [">", 0]}, ["name", "type_label", "current_version"]):
        tv = frappe.get_doc("TC Ticket Type Version", f"{t.name}-S{t.current_version}")
        if tv.allows_client_visibility:
            types.append({"name": t.name, "type_label": t.type_label, "fields": [
                {"field_key": f.field_key, "field_label": f.field_label, "field_type": f.field_type, "is_required": f.is_required, "choices": f.choices}
                for f in tv.fields]})
    return {"projects": projects, "types": types}


@endpoint(("POST",), bucket="portal_write")
def create(data, request_key=None):
    from tesseract_central.api._base import parse_json
    from tesseract_central.tc_ticketing import service

    return service.client_create_ticket(parse_json(data, "data", {}), request_key)


@endpoint(("POST",), bucket="portal_write")
def add_comment(ticket, body, request_key=None):
    from tesseract_central.tc_ticketing import service

    return service.client_add_comment(ticket, body, request_key)


@endpoint(("POST",), bucket="portal_write")
def decide(ticket, action, expected_version, reason=None):
    from tesseract_central.tc_ticketing import service

    return service.client_decide(ticket, action, expected_version, reason)


@endpoint(bucket="portal")
def download_attachment(attachment):
    from tesseract_central.tc_ticketing import attachments

    _client()
    name, content, content_type = attachments.read(attachment, client=True)
    frappe.response["filename"] = name
    frappe.response["filecontent"] = content
    frappe.response["type"] = "download"
    frappe.response["content_type"] = content_type
    frappe.response["display_content_as"] = "attachment"
