"""Frappe hook adapters. They delegate to permissions.access so list queries, document checks,
search and exports share one scope definition."""
from __future__ import annotations

import frappe

from tesseract_central.permissions import access
from tesseract_central.permissions import roles as R
from tesseract_central.utils.common import audit

_READ_PTYPES = {"read", "select", "report", "export", "print", "email", "share"}


# ------------------------------------------------------------ ticket permission
def ticket_query_conditions(user=None):
    """Appended to frappe.get_list on TC Ticket (internal staff only; clients use the portal API)."""
    user = user or frappe.session.user
    if user == "Administrator":
        # Administrator is an infrastructure break-glass identity; it is not a TC person.
        return "1=0"
    ctx = access.get_context(user)
    return access.ticket_scope_sql(ctx, "`tabTC Ticket`")


def ticket_has_permission(doc, ptype=None, user=None, debug=False):
    user = user or frappe.session.user
    name = doc if isinstance(doc, str) else doc.name
    if ptype not in _READ_PTYPES:
        # generic create/write/delete are never allowed; the service layer uses ignore_permissions
        return False
    if not name or (not isinstance(doc, str) and doc.is_new()):
        return False
    ctx = access.get_context(user)
    return access.can_view_ticket(ctx, name)


def _child_ticket(doc):
    return doc if isinstance(doc, str) else doc.get("ticket")


def _child_conditions(doctype: str, user=None):
    user = user or frappe.session.user
    ctx = access.get_context(user)
    if user == "Administrator" or not ctx.internal:
        return "1=0"
    return (
        f"`tab{doctype}`.ticket IN (SELECT t.name FROM `tabTC Ticket` t WHERE "
        + access.ticket_scope_sql(ctx, "t")
        + ")"
    )


def comment_query_conditions(user=None):
    return _child_conditions("TC Ticket Comment", user)


def event_query_conditions(user=None):
    return _child_conditions("TC Ticket Event", user)


def assignment_query_conditions(user=None):
    return _child_conditions("TC Ticket Assignment", user)


def participant_query_conditions(user=None):
    return _child_conditions("TC Ticket Participant", user)


def relationship_query_conditions(user=None):
    return _child_conditions("TC Ticket Relationship", user)


def approval_query_conditions(user=None):
    return _child_conditions("TC Ticket Approval", user)


def attachment_query_conditions(user=None):
    return _child_conditions("TC Ticket Attachment", user)


def sla_query_conditions(user=None):
    return _child_conditions("TC Ticket SLA Instance", user)


def child_has_permission(doc, ptype=None, user=None, debug=False):
    user = user or frappe.session.user
    if ptype not in _READ_PTYPES:
        return False
    ticket = _child_ticket(doc)
    if not ticket:
        return False
    return access.can_view_ticket(access.get_context(user), ticket)


# ------------------------------------------------- change tracking / cache busting
_ROLE_RELEVANT = {
    "TC Person", "TC Role Grant", "TC Organisation Membership", "TC Unit Membership",
    "TC Leadership Appointment", "TC Client Membership", "TC Project Membership",
}


def on_access_doc_change(doc, method=None):
    """Any change to organisation / identity / grant data invalidates cached authorisation,
    re-syncs the baseline Frappe roles, ends sessions for deactivated people, and is audited."""
    _invalidate_for(doc)
    action = {"after_insert": "create", "on_update": "update", "on_trash": "delete"}.get(method, method or "change")
    before = None
    if action == "update":
        prior = doc.get_doc_before_save()
        if prior is None:
            return  # first save is covered by after_insert
        changed = {f: [prior.get(f), doc.get(f)] for f in _tracked_fields(doc) if prior.get(f) != doc.get(f)}
        if not changed:
            return
        before = {k: v[0] for k, v in changed.items()}
        after = {k: v[1] for k, v in changed.items()}
    else:
        after = None if action == "delete" else {f: doc.get(f) for f in _tracked_fields(doc)}
        before = {f: doc.get(f) for f in _tracked_fields(doc)} if action == "delete" else None
    audit(f"{doc.doctype}.{action}", doc.doctype, doc.name, before=before, after=after, reason=doc.get("reason") or doc.get("evidence"))

    if doc.doctype in _ROLE_RELEVANT:
        person = doc.name if doc.doctype == "TC Person" else doc.get("person")
        if person:
            sync_user_roles(person)
    if doc.doctype == "TC Person" and doc.status in ("Inactive", "Quarantined") and doc.user:
        _end_sessions(doc.user)


# Rows that affect exactly one person's context. Everything else (structure, reporting chains,
# delegations) can change many people's scope, so the whole cache is dropped.
_PERSON_SCOPED = {
    "TC Organisation Membership": "person", "TC Unit Membership": "person", "TC Role Grant": "person",
    "TC Leadership Appointment": "person", "TC Client Membership": "person", "TC Project Membership": "person",
}


def _invalidate_for(doc):
    field = _PERSON_SCOPED.get(doc.doctype)
    people = set()
    if doc.doctype == "TC Person":
        people.add(doc.name)
    elif field:
        people.add(doc.get(field))
        prior = doc.get_doc_before_save()
        if prior:
            people.add(prior.get(field))
    users = [frappe.db.get_value("TC Person", p, "user") for p in people if p]
    if not people or not all(users):
        access.invalidate()  # global
        return
    for u in users:
        access.invalidate(u)


def _tracked_fields(doc):
    skip = {"creation", "modified", "modified_by", "owner", "docstatus", "idx", "name", "doctype"}
    return [f.fieldname for f in doc.meta.fields if f.fieldtype not in ("Table", "Section Break", "Column Break") and f.fieldname not in skip]


def _end_sessions(user: str):
    try:
        from frappe.sessions import clear_sessions

        clear_sessions(user, force=True)
    except Exception:  # pragma: no cover
        frappe.log_error(title="TC session invalidation failed", message=frappe.get_traceback())


def sync_user_roles(person: str):
    """Reconcile the TC-managed Frappe roles of a person's user with their effective access.
    Roles outside R.MANAGED_ROLES are never touched. Roles only gate generic DocType access;
    real access is decided by the access context, so a stale role grants nothing."""
    user = frappe.db.get_value("TC Person", person, "user")
    if not user or user == "Administrator":
        return
    ctx = access._build_context(user)
    desired = set()
    if ctx.internal:
        desired.add(R.ROLE_USER)
    if ctx.is_client:
        desired.add(R.ROLE_CLIENT)
    desired |= {g.role for g in ctx.grants if g.role in R.GRANTABLE_ROLES}
    current = {
        r[0] for r in frappe.db.sql("select role from `tabHas Role` where parent=%s and parenttype='User'", user)
    } & set(R.MANAGED_ROLES)
    for role in desired - current:
        frappe.get_doc(
            {"doctype": "Has Role", "parent": user, "parenttype": "User", "parentfield": "roles", "role": role}
        ).insert(ignore_permissions=True)
    for role in current - desired:
        frappe.db.delete("Has Role", {"parent": user, "parenttype": "User", "role": role})
    if desired != current:
        frappe.clear_cache(user=user)
