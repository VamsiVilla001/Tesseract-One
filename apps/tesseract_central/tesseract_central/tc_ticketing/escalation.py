"""Escalations: configured policies turn overdue conditions into *records and notifications*.

Never a reassignment. Recipients come from real configured relationships (owner, the owner's
primary manager, the unit's appointed head, the project manager, or a named person) - never a
silent default to the CEO. A recipient who cannot see the ticket (e.g. a restricted case) gets
nothing: the event is recorded as suppressed so the gap is visible to administrators.
Duplicates are suppressed by (ticket, policy version, threshold, lifecycle segment, recipient).
"""
from __future__ import annotations

from datetime import timedelta

import frappe

from tesseract_central.permissions import access
from tesseract_central.tc_ticketing import events
from tesseract_central.utils.common import service_write, utcnow

OPEN_GROUPS = ("Open", "Assigned", "In Progress", "Blocked", "On Hold", "Review")
_EFF = "state = 'Active' and (valid_from is null or valid_from <= curdate()) and (valid_to is null or valid_to >= curdate())"


def _candidates(policy, now, limit):
    cutoff = now - timedelta(minutes=int(policy.threshold_minutes or 0))
    scope, params = "", {"cutoff": cutoff, "lim": limit, "groups": OPEN_GROUPS}
    if policy.organisation:
        scope += " and t.responsible_org = %(org)s"
        params["org"] = policy.organisation
    if policy.unit_scope:
        scope += " and t.responsible_unit_scope = %(scope)s"
        params["scope"] = policy.unit_scope
    base = "select distinct t.name from `tabTC Ticket` t"
    if policy.trigger == "Overdue":
        sql = f"{base} where t.current_due_at is not null and t.current_due_at <= %(cutoff)s and t.state_group in %(groups)s{scope}"
    elif policy.trigger == "SLA Breach":
        sql = (f"{base} join `tabTC Ticket SLA Instance` i on i.ticket = t.name and i.lifecycle_segment = t.lifecycle_segment "
               f"where i.state = 'Breached' and i.breached_at <= %(cutoff)s and t.state_group in %(groups)s{scope}")
    elif policy.trigger == "Unacknowledged Assignment":
        sql = (f"{base} join `tabTC Ticket Assignment` a on a.ticket = t.name and a.assignment_role = 'Owner' and a.state = 'Pending Acceptance' "
               f"where a.assigned_at <= %(cutoff)s and t.state_group = 'Assigned'{scope}")
    elif policy.trigger == "Review Overdue":
        sql = (f"{base} join `tabTC Ticket Approval` p on p.ticket = t.name and p.state = 'Pending' and p.lifecycle_segment = t.lifecycle_segment "
               f"where p.requested_at <= %(cutoff)s and t.state_group = 'Review'{scope}")
    else:
        return []
    return [r[0] for r in frappe.db.sql(sql + " limit %(lim)s", params)]


def _recipients(policy, t) -> list:
    kind = policy.recipient_kind
    if kind == "Specific Person":
        return [policy.person]
    if kind == "Accountable Owner":
        return [t.accountable_owner] if t.accountable_owner else []
    if kind == "Owner's Manager":
        if not t.accountable_owner:
            return []
        return frappe.db.sql(
            f"select manager from `tabTC Reporting Relationship` where person = %s and relationship_type = 'Primary' and {_EFF}", t.accountable_owner, pluck=True
        )
    if kind == "Unit Head":
        if not t.responsible_unit_scope:
            return []
        return frappe.db.sql(
            f"select person from `tabTC Leadership Appointment` where unit_scope = %s and {_EFF}", t.responsible_unit_scope, pluck=True
        )
    if kind == "Project Manager":
        if not t.project:
            return []
        return frappe.db.sql(
            f"select person from `tabTC Project Membership` where project = %s and project_role = 'Project Manager' and {_EFF}", t.project, pluck=True
        )
    return []


def sweep(now=None, limit: int | None = None) -> int:
    from tesseract_central.utils import config

    now = now or utcnow()
    limit = limit or config.get_int("sweep_batch")
    created = 0
    for policy in frappe.db.get_all("TC Escalation Policy", {"status": "Published"}, "*"):
        for ticket in _candidates(policy, now, limit):
            t = frappe.db.get_value(
                "TC Ticket", ticket, ["name", "accountable_owner", "responsible_unit_scope", "project", "lifecycle_segment"], as_dict=True
            )
            people = _recipients(policy, t) or [None]
            for person in dict.fromkeys(people):
                key = f"{ticket}|{policy.name}|{int(policy.threshold_minutes or 0)}|{t.lifecycle_segment}|{person or '-'}"
                if frappe.db.exists("TC Escalation Event", {"dedupe_key": key}):
                    continue
                user = frappe.db.get_value("TC Person", person, "user") if person else None
                can_see = bool(user) and access.can_view_ticket(access.get_context(user), ticket)
                detail = None if person else "No recipient could be resolved from configured relationships."
                if person and not can_see:
                    detail = "Recipient cannot view this ticket; nothing was sent."
                with service_write():
                    frappe.get_doc(
                        {
                            "doctype": "TC Escalation Event", "ticket": ticket, "policy": policy.name, "trigger": policy.trigger,
                            "lifecycle_segment": t.lifecycle_segment, "recipient": person,
                            "delivery_state": "Queued" if can_see else "Suppressed (no access)", "detail": detail, "dedupe_key": key,
                        }
                    ).insert(ignore_permissions=True)
                if can_see:
                    events.enqueue_outbox("ticket.escalation", ticket, f"esc:{key}", {"person": person, "trigger": policy.trigger})
                created += 1
    return created
