"""SLA engine. Driven by the same transitions that write ticket events, inside the same transaction.

 - the policy and calendar *versions* are pinned on the ticket at submission (snapshot);
 - clocks run in business time of that calendar, pause in the policy's pause state groups and
   resume with the remaining budget;
 - a deadline (current_due_at) is a work commitment and is independent of the SLA;
 - breaches are detected by `sweep`, recorded as events, and never reassign anything.
"""
from __future__ import annotations

import frappe

from tesseract_central.tc_ticketing import events
from tesseract_central.tc_workflows import business_time, sla_config
from tesseract_central.utils.common import service_write, utcnow

DONE_GROUPS = ("Resolved", "Closed")
VOID_GROUPS = ("Cancelled", "Rejected", "Duplicate")
_CAL_CACHE: dict = {}


def calendar(name: str) -> business_time.Calendar:
    hit = _CAL_CACHE.get(name)
    if hit:
        return hit
    doc = frappe.get_doc("TC Working Calendar", name)
    cal = business_time.from_doc(doc)
    if doc.status == "Published":  # immutable once published, safe to memoise
        _CAL_CACHE[name] = cal
    return cal


def pick_policy(doc):
    """Most specific Published policy whose scope matches; None when nothing is configured."""
    rows = frappe.db.sql(
        """select name, calendar, ticket_type, priority, organisation, version from `tabTC SLA Policy`
           where status = 'Published' and (ticket_type is null or ticket_type = '' or ticket_type = %(t)s)
             and (priority is null or priority = '' or priority = %(p)s)
             and (organisation is null or organisation = '' or organisation = %(o)s)""",
        {"t": doc.ticket_type, "p": doc.priority, "o": doc.responsible_org},
        as_dict=True,
    )
    if not rows:
        return None
    return max(rows, key=lambda r: (sum(bool(r[k]) for k in ("ticket_type", "priority", "organisation")), r.version, r.name))


def _instances(ticket: str, states=("Running", "Paused")):
    return frappe.db.sql(
        "select * from `tabTC Ticket SLA Instance` where ticket = %s and state in %s for update", (ticket, tuple(states)), as_dict=True
    )


def _set(name, values):
    frappe.db.set_value("TC Ticket SLA Instance", name, values, update_modified=False)


def _start(doc, metric, policy, cal_name, target, now):
    if not target:
        return
    key = f"{doc.name}|{doc.lifecycle_segment}|{metric}"
    if frappe.db.exists("TC Ticket SLA Instance", {"instance_key": key}):
        return
    with service_write():
        frappe.get_doc(
            {
                "doctype": "TC Ticket SLA Instance", "ticket": doc.name, "lifecycle_segment": doc.lifecycle_segment, "metric": metric,
                "policy": policy, "calendar": cal_name, "state": "Running", "started_at": now, "running_since": now,
                "target_minutes": int(target), "consumed_minutes": 0,
                "due_at": business_time.add_minutes(calendar(cal_name), now, int(target)), "instance_key": key,
            }
        ).insert(ignore_permissions=True)


def on_transition(doc, from_group, to_group, now, reason=None, new_segment=False):
    """Called by the ticket service before the ticket row is saved (row lock held)."""
    if from_group == "Draft" and to_group not in ("Draft",) + VOID_GROUPS:
        pol = pick_policy(doc)
        if pol:
            doc.sla_policy, doc.calendar = pol.name, pol.calendar
            p = frappe.db.get_value("TC SLA Policy", pol.name, ["first_response_minutes", "resolution_minutes"], as_dict=True)
            _start(doc, "First Response", pol.name, pol.calendar, p.first_response_minutes, now)
            _start(doc, "Resolution", pol.name, pol.calendar, p.resolution_minutes, now)
        return
    if not doc.sla_policy:
        return
    cal = calendar(doc.calendar)
    if new_segment:  # reopen: a fresh resolution clock for the new lifecycle segment
        target = frappe.db.get_value("TC SLA Policy", doc.sla_policy, "resolution_minutes")
        _start(doc, "Resolution", doc.sla_policy, doc.calendar, target, now)
        return
    pause = sla_config.parse_groups(frappe.db.get_value("TC SLA Policy", doc.sla_policy, "pause_groups"))
    for inst in _instances(doc.name):
        if to_group in VOID_GROUPS:
            _set(inst.name, {"state": "Cancelled", "due_at": None, "running_since": None})
        elif to_group in DONE_GROUPS and inst.metric == "Resolution":
            _set(inst.name, {"state": "Met", "met_at": now, "running_since": None})
        elif to_group in pause and inst.state == "Running":
            used = int(inst.consumed_minutes or 0) + business_time.minutes_between(cal, inst.running_since, now)
            _set(inst.name, {"state": "Paused", "consumed_minutes": used, "running_since": None, "due_at": None, "pause_reason": reason})
        elif to_group not in pause and inst.state == "Paused":
            left = max(0, int(inst.target_minutes) - int(inst.consumed_minutes or 0))
            _set(inst.name, {"state": "Running", "running_since": now, "due_at": business_time.add_minutes(cal, now, left), "pause_reason": None})


def on_first_response(doc, now):
    """First meaningful response stops the first-response clock (a breached one stays breached)."""
    for inst in _instances(doc.name):
        if inst.metric == "First Response":
            _set(inst.name, {"state": "Met", "met_at": now, "running_since": None})


def for_ticket(ticket: str) -> list[dict]:
    return frappe.db.sql(
        """select metric, state, lifecycle_segment, target_minutes, consumed_minutes, started_at, due_at, met_at, breached_at, pause_reason, policy
           from `tabTC Ticket SLA Instance` where ticket = %s order by lifecycle_segment, metric""",
        ticket,
        as_dict=True,
    )


def sweep(now=None, limit: int | None = None) -> int:
    """Mark overdue running clocks as breached and record it on the ticket. Idempotent."""
    from tesseract_central.utils import config

    now = now or utcnow()
    limit = limit or config.get_int("sweep_batch")
    rows = frappe.db.sql(
        "select name, ticket from `tabTC Ticket SLA Instance` where state = 'Running' and due_at is not null and due_at < %s order by due_at limit %s",
        (now, limit),
    )
    done = 0
    for name, ticket in rows:
        doc = frappe.get_doc("TC Ticket", ticket, for_update=True)
        inst = frappe.db.sql("select * from `tabTC Ticket SLA Instance` where name = %s for update", name, as_dict=True)[0]
        if inst.state != "Running" or not inst.due_at or inst.due_at >= now:
            continue  # changed while we waited for the lock
        _set(name, {"state": "Breached", "breached_at": inst.due_at, "running_since": None})
        events.append_event(doc, "sla_breached", None, payload={"metric": inst.metric, "due_at": str(inst.due_at), "policy": inst.policy}, notify=False)
        done += 1
    return done


def run_sweeps():
    """Scheduler entry point (every minute): SLA breaches first, then escalation policies."""
    from tesseract_central.tc_ticketing import escalation

    sweep()
    escalation.sweep()
    if not frappe.flags.in_test:
        frappe.db.commit()
