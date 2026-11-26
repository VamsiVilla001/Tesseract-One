"""Retention for technical tables (daily). Business history (tickets, events, audit) is never purged
here: its retention / legal-hold policy is an open decision (handoff section 15)."""
import frappe

from tesseract_central.utils import config


def _cfg(key):
    return config.get_int("retention_batch" if key == "batch" else key)


def purge():
    """Bounded deletes so the job never holds long locks; reruns continue where it stopped."""
    out = {}
    batch = _cfg("batch")
    frappe.db.sql("delete from `tabTC Idempotency Record` where expires_at is not null and expires_at < now() limit %s", batch)
    out["idempotency"] = frappe.db.sql("select row_count()")[0][0]
    frappe.db.sql(
        "delete from `tabTC Outbox Event` where state = 'Delivered' and delivered_at < date_sub(now(), interval %s day) limit %s",
        (_cfg("outbox_delivered_days"), batch),
    )
    out["outbox_delivered"] = frappe.db.sql("select row_count()")[0][0]
    frappe.db.sql(
        "delete from `tabTC Outbox Event` where state = 'Dead' and modified < date_sub(now(), interval %s day) limit %s",
        (_cfg("outbox_dead_days"), batch),
    )
    out["outbox_dead"] = frappe.db.sql("select row_count()")[0][0]
    if not frappe.flags.in_test:  # unit tests run inside one rolled-back transaction
        frappe.db.commit()
    return out
