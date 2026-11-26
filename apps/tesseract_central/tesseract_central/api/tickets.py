"""Ticketing API (v1): /api/method/tesseract_central.api.tickets.<name>

Reads: GET or POST. Mutations: POST only. The actor is always the authenticated session user;
nothing about identity, role or scope is accepted from the payload.
"""
from __future__ import annotations

import csv
import io

import frappe

from tesseract_central.api._base import endpoint, parse_json
from tesseract_central.permissions import access
from tesseract_central.tc_ticketing import queries, service
from tesseract_central.utils.common import TCForbidden, TCValidationError, throw

API_VERSION = 1


# ------------------------------------------------------------------------- reads
@endpoint()
def meta():
    """Static UI configuration: active types with their current schema, priorities, creatable orgs/queues."""
    ctx = access.get_context()
    if not ctx.internal:
        throw(TCForbidden, "You do not have access to Tesseract Central.")
    types = []
    for t in frappe.db.get_all("TC Ticket Type", {"is_active": 1, "current_version": [">", 0]}, ["name", "type_label", "category", "current_version"], order_by="type_label"):
        tv = frappe.get_doc("TC Ticket Type Version", f"{t.name}-S{t.current_version}")
        types.append(
            {
                **t, "default_priority": tv.default_priority, "default_visibility": tv.default_visibility,
                "requires_acceptance_criteria": tv.requires_acceptance_criteria, "allows_client_visibility": tv.allows_client_visibility,
                "fields": [{"field_key": f.field_key, "field_label": f.field_label, "field_type": f.field_type,
                            "is_required": f.is_required, "choices": f.choices} for f in tv.fields],
            }
        )
    orgs = frappe.db.get_all("TC Organisation", {"is_active": 1}, ["name", "org_name", "org_type"], order_by="org_name")
    scopes = frappe.db.sql(
        """select s.name, s.organisation, u.unit_label, u.unit_type, s.region from `tabTC Unit Scope` s
           join `tabTC Organisation Unit` u on u.name = s.unit where s.is_active = 1 order by u.unit_label""",
        as_dict=True,
    )
    projects = frappe.db.sql(
        "select name, project_name, responsible_organisation, external_organisation from `tabTC Project` where status in ('Planned','Active','On Hold') "
        "and (name in %(mine)s or responsible_organisation in %(orgs)s) order by project_name",
        {"mine": list(ctx.member_projects) or [""], "orgs": list(ctx.org_ids) or [""]},
        as_dict=True,
    )
    return {
        "api_version": API_VERSION, "types": types, "organisations": orgs, "queues": scopes, "projects": projects,
        "priorities": frappe.db.get_all("TC Priority", {"is_active": 1}, pluck="name", order_by="`rank` asc"), "visibilities": list(service.VISIBILITY_ORDER),
        "my_organisations": sorted(ctx.org_ids),
    }


@endpoint(bucket="list")
def list_tickets(filters=None, scope="all", search=None, order_by="modified desc", page=1, limit=25, organisation=None):
    return queries.list_tickets(parse_json(filters, "filters", {}), scope, search, order_by, page, limit, organisation or _stored_org())


@endpoint(bucket="get")
def get(ticket):
    return queries.get_ticket(ticket)


@endpoint()
def my_work(organisation=None):
    return queries.my_work(organisation or _stored_org())


@endpoint()
def department_queue(organisation=None, unit_scope=None):
    return queries.department_queue(organisation or _stored_org(), unit_scope)


@endpoint()
def approvals_inbox():
    return queries.approvals_inbox()


@endpoint()
def board(organisation=None, filters=None):
    return queries.board(organisation or _stored_org(), parse_json(filters, "filters", {}))


@endpoint(bucket="suggest")
def suggest(search, limit=10):
    return queries.suggest(search, limit)


@endpoint(methods=("GET", "POST"), bucket="export")
def export_csv(filters=None, scope="all", search=None, organisation=None):
    """CSV with the *same* scope predicate as the list; formula-injection-safe cells."""
    rows = queries.export_rows(parse_json(filters, "filters", {}), scope, search, organisation or _stored_org())
    cols = ["name", "subject", "status", "state_group", "priority", "ticket_type", "responsible_org", "requester_name", "owner_name", "current_due_at"]
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(cols)
    for r in rows:
        w.writerow([_csv_safe(r.get(c)) for c in cols])
    frappe.response["filename"] = "tickets.csv"
    frappe.response["filecontent"] = out.getvalue()
    frappe.response["type"] = "download"


def _csv_safe(v):
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


@endpoint()
def candidates(ticket, search=None):
    ctx = access.get_context()
    if not access.can_manage_ticket(ctx, ticket) and not _is_owner(ctx, ticket):
        throw(TCForbidden, "You cannot assign this ticket.")
    return service.candidate_pool(ticket, search)


def _is_owner(ctx, ticket):
    return ctx.person and frappe.db.get_value("TC Ticket", ticket, "accountable_owner") == ctx.person and access.can_view_ticket(ctx, ticket)


def _stored_org():
    from tesseract_central.utils.common import cache

    return cache().hget("tc_active_org", frappe.session.user)


# ---------------------------------------------------------------------- mutations
@endpoint(("POST",), bucket="create")
def create(data, request_key=None):
    out = service.create_ticket(parse_json(data, "data", {}), request_key)
    return {**out, "ticket_detail": queries.get_ticket(out["ticket"])}


@endpoint(("POST",), bucket="mutate")
def assign(ticket, owner, expected_version, reason=None, assignees=None, allow_cross_org=0, request_key=None):
    return service.assign(
        ticket, owner, expected_version, reason=reason, assignees=parse_json(assignees, "assignees", []),
        allow_cross_org=bool(int(allow_cross_org or 0)), request_key=request_key,
    )


@endpoint(("POST",), bucket="mutate")
def transition(ticket, action, expected_version, reason=None, evidence=None, request_key=None):
    return service.transition(ticket, action, expected_version, reason=reason, evidence=evidence, request_key=request_key)


@endpoint(("POST",), bucket="comment")
def add_comment(ticket, body, visibility="Internal", request_key=None):
    return service.add_comment(ticket, body, visibility, request_key)


@endpoint(("POST",), bucket="mutate")
def add_relationship(ticket, target, relation, expected_version, mandatory=1):
    return service.add_relationship(ticket, target, relation, expected_version, mandatory=bool(int(mandatory)))


@endpoint(("POST",), bucket="mutate")
def waive_relationship(relationship, reason, expected_version):
    return service.waive_relationship(relationship, reason, expected_version)


@endpoint(("POST",), bucket="mutate")
def revise_deadline(ticket, new_due_at, reason, expected_version):
    return service.revise_deadline(ticket, new_due_at, reason, expected_version)


@endpoint(("POST",), bucket="mutate")
def route_to_queue(ticket, unit_scope, reason, expected_version):
    return service.route_to_queue(ticket, unit_scope, reason, expected_version)


@endpoint(("POST",), bucket="mutate")
def set_client_visibility(ticket, visible, reason, expected_version):
    return service.set_client_visibility(ticket, bool(int(visible)), reason, expected_version)


@endpoint(("POST",), bucket="mutate")
def add_participant(ticket, person, role, expected_version, reason=None):
    return service.add_participant(ticket, person, role, reason, expected_version)


@endpoint(("POST",), bucket="mutate")
def remove_participant(ticket, person, role, expected_version):
    return service.remove_participant(ticket, person, role, expected_version)


# -------------------------------------------------------------------- attachments
def _uploaded_file():
    """Read one multipart file with a hard size cap (never trust Content-Length alone)."""
    from tesseract_central.tc_ticketing import attachments

    f = frappe.request.files.get("file") if getattr(frappe, "request", None) else None
    if not f:
        throw(TCValidationError, "Attach a file in the 'file' form field.", field="file")
    content = f.stream.read(attachments.max_bytes() + 1)
    return f.filename, content


def _send_file(name, content, content_type):
    frappe.response["filename"] = name
    frappe.response["filecontent"] = content
    frappe.response["type"] = "download"
    frappe.response["content_type"] = content_type
    frappe.response["display_content_as"] = "attachment"  # never render uploads inline


@endpoint(("POST",), bucket="upload")
def upload_attachment(ticket, visibility="Internal", supersedes=None):
    from tesseract_central.tc_ticketing import attachments

    name, content = _uploaded_file()
    return attachments.add(ticket, name, content, visibility, supersedes or None)


@endpoint(bucket="download")
def download_attachment(attachment):
    from tesseract_central.tc_ticketing import attachments

    _send_file(*attachments.read(attachment))
