"""Operational measurements derived from immutable events (handoff section 6.9).

Per lifecycle segment. Unmeasured values are None - never silently zero. Elapsed time is
wall-clock here; business-time/SLA calculation joins in Slice 3 with working calendars.
"""
from __future__ import annotations

import json

import frappe
from frappe.utils import get_datetime


def _secs(a, b):
    if a is None or b is None:
        return None
    return max(0, int((get_datetime(b) - get_datetime(a)).total_seconds()))


def _union_seconds(intervals) -> int:
    total, cur_s, cur_e = 0, None, None
    for s, e in sorted(intervals):
        if cur_e is None or s > cur_e:
            if cur_e is not None:
                total += int((cur_e - cur_s).total_seconds())
            cur_s, cur_e = s, e
        else:
            cur_e = max(cur_e, e)
    if cur_e is not None:
        total += int((cur_e - cur_s).total_seconds())
    return total


def ticket_metrics(ticket: str) -> dict:
    events = frappe.db.sql(
        "select sequence, event_type, actor, occurred_at, from_status, to_status, lifecycle_segment, payload_json "
        "from `tabTC Ticket Event` where ticket=%s order by sequence",
        ticket,
        as_dict=True,
    )
    t = frappe.db.get_value("TC Ticket", ticket, ["requester", "current_due_at", "original_due_at", "state_group"], as_dict=True)
    segments: dict = {}
    now = frappe.utils.now_datetime()

    def seg(n):
        return segments.setdefault(
            n,
            {
                "segment": n, "submitted_at": None, "assigned_at": None, "accepted_at": None, "first_response_at": None,
                "resolved_at": None, "closed_at": None, "blocked": [], "_blocked_open": None, "rework_count": 0,
            },
        )

    for e in events:
        p = json.loads(e.payload_json) if e.payload_json else {}
        s = seg(e.lifecycle_segment)
        at = get_datetime(e.occurred_at)
        eff, act = p.get("effect"), p.get("action_key")
        if e.event_type == "transition":
            if p.get("from_group") == "Draft" and p.get("to_group") != "Draft" and not s["submitted_at"]:  # by state group, not action name
                s["submitted_at"] = at
            if eff == "Assign Owner" and not s["assigned_at"]:
                s["assigned_at"] = at
            if eff == "Accept Assignment" and not s["accepted_at"]:
                s["accepted_at"] = at
                if e.actor != t.requester and not s["first_response_at"]:
                    s["first_response_at"] = at
            if eff == "Record Rework":
                s["rework_count"] += 1
            if p.get("to_group") == "Blocked" and p.get("from_group") != "Blocked":
                s["_blocked_open"] = at
            elif p.get("from_group") == "Blocked" and s["_blocked_open"]:
                s["blocked"].append((s["_blocked_open"], at))
                s["_blocked_open"] = None
            if p.get("to_group") == "Resolved" and not s["resolved_at"]:
                s["resolved_at"] = at
            if p.get("to_group") == "Closed" and not s["closed_at"]:
                s["closed_at"] = at
        elif e.event_type == "comment_added" and e.actor != t.requester and not s["first_response_at"]:
            s["first_response_at"] = at

    out = []
    for n in sorted(segments):
        s = segments[n]
        open_block = s["_blocked_open"]
        intervals = list(s["blocked"]) + ([(open_block, now)] if open_block else [])
        started = s["accepted_at"]
        out.append(
            {
                "segment": n,
                "acceptance_latency_s": _secs(s["assigned_at"], s["accepted_at"]),
                "first_response_s": _secs(s["submitted_at"], s["first_response_at"]),
                "lead_time_s": _secs(s["submitted_at"], s["closed_at"]),
                "cycle_time_s": _secs(started, s["resolved_at"]),
                "blocked_s": _union_seconds(intervals) if intervals else (0 if started else None),
                "rework_count": s["rework_count"],
                "resolved_at": s["resolved_at"],
                "delivery_variance_s": _delivery_variance(s["resolved_at"], t.current_due_at),
                "delivery_variance_vs_original_s": _delivery_variance(s["resolved_at"], t.original_due_at),
            }
        )
    return {"segments": out, "definition": "Event-derived, wall-clock. Null means not measured (not zero)."}


def _delivery_variance(resolved_at, due):
    """Positive = late, negative = early. None when either side is unknown."""
    if not resolved_at or not due:
        return None
    return int((get_datetime(resolved_at) - get_datetime(due)).total_seconds())
