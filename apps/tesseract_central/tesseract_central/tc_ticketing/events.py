"""Append-only ticket events and the durable outbox (written in the same transaction)."""
from __future__ import annotations

import frappe

from tesseract_central.utils.common import service_write, to_json, utcnow


def next_sequence(ticket_doc) -> int:
    """Advance the per-ticket counter. Call only while holding the ticket row lock."""
    seq = int(ticket_doc.event_seq or 0) + 1
    frappe.db.set_value("TC Ticket", ticket_doc.name, "event_seq", seq, update_modified=False)
    ticket_doc.event_seq = seq
    return seq


def append_event(
    ticket_doc,
    event_type: str,
    actor_person: str | None,
    *,
    from_status: str | None = None,
    to_status: str | None = None,
    reason: str | None = None,
    payload: dict | None = None,
    notify: bool = True,
):
    seq = next_sequence(ticket_doc)
    with service_write():
        ev = frappe.get_doc(
            {
                "doctype": "TC Ticket Event",
                "ticket": ticket_doc.name,
                "sequence": seq,
                "event_type": event_type,
                "actor": actor_person,
                "actor_user": frappe.session.user,
                "occurred_at": utcnow(),
                "from_status": from_status,
                "to_status": to_status,
                "lifecycle_segment": ticket_doc.lifecycle_segment,
                "reason": reason,
                "payload_json": to_json(payload),
                "correlation_id": getattr(frappe.local, "tc_correlation_id", None),
                "event_key": f"{ticket_doc.name}:{seq}",
            }
        )
        ev.insert(ignore_permissions=True)
    if notify:
        enqueue_outbox(f"ticket.{event_type}", ticket_doc.name, f"{ticket_doc.name}:{seq}:{event_type}", payload or {})
    return ev


def enqueue_outbox(event_type: str, ticket: str, event_key: str, payload: dict):
    """Durable, deduplicated by event_key. Workers deliver after commit; never inside the lock."""
    if frappe.db.exists("TC Outbox Event", {"event_key": event_key}):
        return
    with service_write():
        frappe.get_doc(
            {
                "doctype": "TC Outbox Event",
                "event_key": event_key,
                "event_type": event_type,
                "ticket": ticket,
                "payload_json": to_json({**payload, "actor_user": frappe.session.user}),
                "state": "Pending",
                "attempts": 0,
                "next_attempt_at": utcnow(),
            }
        ).insert(ignore_permissions=True)
    if not frappe.flags.in_test:
        frappe.enqueue(
            "tesseract_central.tc_ticketing.outbox.process_outbox",
            queue="short",
            enqueue_after_commit=True,
            job_id="tc-outbox-drain",
            deduplicate=True,
        )
