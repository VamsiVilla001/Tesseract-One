"""Validation for versioned calendars, SLA policies and escalation policies (configuration as data).
No thresholds or targets are defaulted here: every value is an explicit, published configuration."""
from __future__ import annotations

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import frappe

from tesseract_central.tc_workflows import business_time
from tesseract_central.utils.common import TCValidationError, throw

STATE_GROUPS = {"Open", "Assigned", "In Progress", "Blocked", "On Hold", "Review", "Resolved"}


def validate_calendar(doc):
    try:
        ZoneInfo(doc.timezone)
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        throw(TCValidationError, f"'{doc.timezone}' is not a valid IANA timezone.", field="timezone")
    per_day: dict = {}
    for row in doc.intervals:
        a, b = business_time._mins(row.start_time), business_time._mins(row.end_time)
        if b <= a:
            throw(TCValidationError, f"{row.weekday}: end time must be after start time.", field="intervals")
        for x, y in per_day.get(row.weekday, []):
            if a < y and x < b:
                throw(TCValidationError, f"{row.weekday}: working intervals overlap.", field="intervals")
        per_day.setdefault(row.weekday, []).append((a, b))
    if not per_day:
        throw(TCValidationError, "A calendar needs at least one working interval.", field="intervals")
    dates = [str(h.holiday_date) for h in doc.holidays]
    if len(dates) != len(set(dates)):
        throw(TCValidationError, "Duplicate holiday dates.", field="holidays")


def parse_groups(raw) -> set:
    return {g.strip() for g in (raw or "").split(",") if g.strip()}


def validate_sla_policy(doc):
    if not (doc.first_response_minutes or doc.resolution_minutes):
        throw(TCValidationError, "Set at least one target (first response or resolution).", field="resolution_minutes")
    for field in ("first_response_minutes", "resolution_minutes"):
        if doc.get(field) and int(doc.get(field)) < 0:
            throw(TCValidationError, "Targets cannot be negative.", field=field)
    bad = parse_groups(doc.pause_groups) - STATE_GROUPS
    if bad:
        throw(TCValidationError, f"Unknown pause state groups: {', '.join(sorted(bad))}.", field="pause_groups")
    if doc.status == "Published" and frappe.db.get_value("TC Working Calendar", doc.calendar, "status") != "Published":
        throw(TCValidationError, "The calendar must be Published.", field="calendar")


def validate_escalation_policy(doc):
    if (doc.threshold_minutes or 0) < 0:
        throw(TCValidationError, "Threshold cannot be negative.", field="threshold_minutes")
    if doc.recipient_kind == "Specific Person" and not doc.person:
        throw(TCValidationError, "Choose the person to notify.", field="person")
    if doc.recipient_kind != "Specific Person":
        doc.person = None
