"""Outbox worker: delivers in-app notifications after commit. Idempotent and retry-safe.

Recipients are re-checked against the ticket scope predicate at delivery time, so a
notification can never reveal a ticket (or even its title) to someone who cannot open it.
"""
from __future__ import annotations

import json
from datetime import timedelta

import frappe

from tesseract_central.permissions import access
from tesseract_central.utils import config
from tesseract_central.utils.common import service_write, utcnow



def process_outbox(limit: int | None = None):
    limit = limit or config.get_int("outbox_batch")
    rows = frappe.db.sql(
        """select name from `tabTC Outbox Event` where state in ('Pending','Failed')
           and (next_attempt_at is null or next_attempt_at <= %s) order by creation limit %s""",
        (utcnow(), limit),
    )
    done = 0
    for (name,) in rows:
        if _claim(name):
            _deliver(name)
            done += 1
    return done


def _commit():
    # tests run inside one rolled-back transaction; workers commit per event
    if not frappe.flags.in_test:
        frappe.db.commit()


def _claim(name: str) -> bool:
    n = frappe.db.sql(
        "update `tabTC Outbox Event` set state='Processing' where name=%s and state in ('Pending','Failed')", name
    )
    _commit()
    return bool(frappe.db.sql("select 1 from `tabTC Outbox Event` where name=%s and state='Processing'", name))


def _deliver(name: str):
    ev = frappe.get_doc("TC Outbox Event", name)
    frappe.db.savepoint("tc_deliver")
    try:
        payload = json.loads(ev.payload_json or "{}")
        already = set(payload.get("_delivered", []))
        for user, subject in _notifications(ev, payload):
            if user in already:
                continue
            _notify(user, ev.ticket, subject)
            already.add(user)
        payload["_delivered"] = sorted(already)
        frappe.db.set_value(
            "TC Outbox Event", name,
            {"state": "Delivered", "delivered_at": utcnow(), "payload_json": json.dumps(payload), "last_error": None},
            update_modified=False,
        )
    except Exception:
        attempts = (ev.attempts or 0) + 1
        frappe.db.rollback(save_point="tc_deliver")
        frappe.db.set_value(
            "TC Outbox Event", name,
            {
                "state": "Dead" if attempts >= config.get_int("outbox_max_attempts") else "Failed",
                "attempts": attempts,
                "next_attempt_at": utcnow() + timedelta(seconds=min(3600, 30 * 2 ** attempts)),
                "last_error": frappe.get_traceback()[-1500:],
            },
            update_modified=False,
        )
        frappe.log_error(title=f"TC outbox {name} failed", message=frappe.get_traceback())
    _commit()


def _user_of(person: str | None) -> str | None:
    return frappe.db.get_value("TC Person", person, "user") if person else None


def _notifications(ev, payload: dict):
    """-> [(user, subject)] for this event. Subjects never contain ticket titles."""
    if not ev.ticket:
        return
    t = frappe.db.get_value("TC Ticket", ev.ticket, ["requester", "accountable_owner", "status", "name"], as_dict=True)
    if not t:
        return
    actor = payload.get("actor_user")
    kind = ev.event_type
    targets: list[tuple[str | None, str]] = []
    if kind == "ticket.transition":
        action, effect = payload.get("action_key"), payload.get("effect")
        if effect == "Assign Owner":
            targets.append((payload.get("owner") or t.accountable_owner, f"{t.name} was assigned to you"))
        if effect == "Request Review":
            for r in frappe.db.get_all("TC Ticket Approval", {"ticket": ev.ticket, "state": "Pending"}, ["approver"]):
                targets.append((r.approver, f"{t.name} is waiting for your review"))
        targets.append((t.requester, f"{t.name} moved to {payload.get('to_group')}"))
        targets.append((t.accountable_owner, f"{t.name} moved to {payload.get('to_group')}"))
    elif kind == "ticket.comment_added":
        targets.append((t.requester, f"New comment on {t.name}"))
        targets.append((t.accountable_owner, f"New comment on {t.name}"))
    elif kind == "ticket.escalation":
        targets.append((payload.get("person"), f"Escalation on {t.name}: {payload.get('trigger')}"))
    elif kind == "ticket.attachment_added":
        targets.append((t.requester, f"New file on {t.name}"))
        targets.append((t.accountable_owner, f"New file on {t.name}"))
    elif kind == "ticket.participant_added":
        targets.append((payload.get("person"), f"You were added to {t.name}"))
    seen = set()
    for person, subject in targets:
        user = _user_of(person)
        if not user or user == actor or user in seen:
            continue
        seen.add(user)
        ctx = access.get_context(user)
        # re-check scope at delivery time: internal scope, or the client projection for client-facing events only
        client_ok = (
            ctx.is_client and kind in ("ticket.transition", "ticket.comment_added", "ticket.attachment_added")
            and payload.get("visibility") != "Internal" and access.can_view_ticket_as_client(ctx, ev.ticket)
        )
        if (ctx.internal and access.can_view_ticket(ctx, ev.ticket)) or client_ok:
            yield user, subject


def _notify(user: str, ticket: str, subject: str):
    doc = frappe.get_doc(
        {
            "doctype": "Notification Log",
            "for_user": user,
            "from_user": "Administrator",
            "type": "Alert",
            "document_type": "TC Ticket",
            "document_name": ticket,
            "subject": subject,
        }
    )
    doc.flags.ignore_permissions = True
    doc.insert()
