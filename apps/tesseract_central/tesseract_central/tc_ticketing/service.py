"""Ticket service layer: the ONLY code path that mutates tickets.

Every mutation: derives the actor from the session (never from the payload), checks scope and
action-specific permission server-side, takes the ticket row lock, enforces optimistic
concurrency (`expected_version`), appends an immutable event, and writes a durable outbox row in
the same transaction. Workflow rules come from the pinned TC Workflow version (data), not code.
"""
from __future__ import annotations

import json

import frappe
from frappe.utils import cint, get_datetime
from frappe.utils.html_utils import clean_html

from tesseract_central.permissions import access
from tesseract_central.tc_ticketing import events, sla
from tesseract_central.tc_ticketing.idempotency import run_idempotent
from tesseract_central.tc_ticketing.schema import validate_custom_fields
from tesseract_central.tc_workflows import engine
from tesseract_central.utils import config
from tesseract_central.utils.common import (
    TCConflict,
    TCForbidden,
    TCInvalidTransition,
    TCNotFound,
    TCValidationError,
    check_len,
    service_write,
    throw,
    utcnow,
)

# widest -> narrowest. A requester may keep the type default or narrow it, never widen it.
VISIBILITY_ORDER = ("Organisation", "Unit", "Project", "Participants", "Restricted")
TERMINAL_GROUPS = ("Closed", "Cancelled", "Rejected", "Duplicate")
MAX_SUBJECT = 240  # column width of TC Ticket.subject (schema, not policy)
PARTICIPANT_ROLES = ("Contributor", "Watcher", "Reviewer", "Approver", "Client Reviewer", "Excluded (Conflict)")


# ------------------------------------------------------------------ small helpers
def _ctx() -> access.AccessContext:
    ctx = access.get_context()
    if not ctx.internal:
        throw(TCForbidden, "You do not have access to Tesseract Central.")
    return ctx


def _visible(ctx, ticket: str):
    """404 for both 'does not exist' and 'not yours' so existence never leaks."""
    if not ticket or not access.can_view_ticket(ctx, ticket):
        throw(TCNotFound, "Ticket not found.", ticket=ticket)


def _lock(ticket: str):
    if not frappe.db.exists("TC Ticket", ticket):
        throw(TCNotFound, "Ticket not found.", ticket=ticket)
    return frappe.get_doc("TC Ticket", ticket, for_update=True)


def _check_version(doc, expected):
    if expected is None or expected == "":
        throw(TCValidationError, "expected_version is required.", field="expected_version")
    if cint(expected) != cint(doc.version):
        throw(
            TCConflict,
            "This ticket changed since you loaded it. Reload and retry.",
            ticket=doc.name,
            current_version=cint(doc.version),
        )


def _q_locked(sql: str, params=None, as_dict=True):
    """Read the latest committed state inside a mutation (REPEATABLE READ snapshots can be stale)."""
    return frappe.db.sql(sql + " for update", params, as_dict=as_dict)


def _require_open(doc):
    if doc.state_group in TERMINAL_GROUPS:
        throw(TCInvalidTransition, "This ticket is closed and read-only.", ticket=doc.name)


def _reason(value, required=False, label="A reason"):
    value = (value or "").strip()
    if required and not value:
        throw(TCValidationError, f"{label} is required.", field="reason")
    check_len(value, "reason", config.get_int("max_reason_chars"))
    return value or None


def _bump(doc):
    doc.version = cint(doc.version) + 1


def _save(doc):
    doc.flags.ignore_permissions = True
    with service_write():
        doc.save()


def _summary(doc) -> dict:
    return {"ticket": doc.name, "version": cint(doc.version), "status": doc.status, "state_group": doc.state_group}


# --------------------------------------------------------------------- actor roles
def actor_kinds(ctx, doc) -> set:
    """Which workflow actor kinds does the caller hold on this ticket right now?"""
    me = ctx.person
    if access.is_excluded(ctx, doc.name):
        return set()
    kinds = set()
    if doc.requester == me:
        kinds.add("Requester")
    if doc.accountable_owner == me:
        kinds.add("Accountable Owner")
    if frappe.db.exists(
        "TC Ticket Assignment", {"ticket": doc.name, "person": me, "assignment_role": "Assignee", "state": ["in", ["Pending Acceptance", "Accepted"]]}
    ):
        kinds.add("Assignee")
    for r in frappe.db.sql(
        "select participant_role from `tabTC Ticket Participant` where ticket=%s and person=%s and state='Active'", (doc.name, me)
    ):
        if r[0] in ("Reviewer", "Approver"):
            kinds.add(r[0])
    pending = frappe.db.exists(
        "TC Ticket Approval", {"ticket": doc.name, "approver": me, "state": "Pending", "lifecycle_segment": doc.lifecycle_segment}
    )
    if pending:
        kinds.add("Approver")
    if _delegated_approver_rows(ctx, doc):
        kinds.add("Approver")
    if access.can_manage_ticket(ctx, doc.name):
        kinds.add("Ticket Manager")
    return kinds


def _delegated_approver_rows(ctx, doc) -> list:
    return frappe.db.sql(
        """select a.name from `tabTC Ticket Approval` a
           join `tabTC Delegated Authority` d on d.principal = a.approver
           where a.ticket=%(t)s and a.state='Pending' and a.lifecycle_segment=%(seg)s
             and d.delegate=%(me)s and d.operation='Approve Tickets' and d.state='Active'
             and (d.valid_from is null or d.valid_from <= curdate()) and (d.valid_to is null or d.valid_to >= curdate())""",
        {"t": doc.name, "me": ctx.person, "seg": doc.lifecycle_segment},
        as_dict=True,
    )


def _active_assignee_ids(ticket: str) -> set:
    return {
        r[0]
        for r in _q_locked(
            "select person from `tabTC Ticket Assignment` where ticket=%s and state in ('Pending Acceptance','Accepted') and person is not null",
            ticket,
            as_dict=False,
        )
    }


# ------------------------------------------------------------------ candidate pool
def person_in_pool(person: str, org: str | None, scope: str | None) -> bool:
    eff = "state='Active' and (valid_from is null or valid_from <= curdate()) and (valid_to is null or valid_to >= curdate())"
    ok = frappe.db.sql(
        f"""select 1 from `tabTC Person` p join `tabUser` u on u.name=p.user and u.enabled=1
            where p.name=%(p)s and p.status='Active' and p.identity_state='Verified'
              and (exists(select 1 from `tabTC Organisation Membership` m where m.person=p.name and m.organisation=%(o)s and m.{eff})
                or exists(select 1 from `tabTC Unit Membership` um where um.person=p.name and um.unit_scope=%(s)s and um.{eff}))""",
        {"p": person, "o": org or "", "s": scope or ""},
    )
    return bool(ok)


def person_is_active(person: str) -> bool:
    return bool(
        frappe.db.sql(
            "select 1 from `tabTC Person` p join `tabUser` u on u.name=p.user and u.enabled=1 "
            "where p.name=%s and p.status='Active' and p.identity_state='Verified'",
            person,
        )
    )


def candidate_pool(ticket: str, search: str | None = None, limit: int = 50) -> list[dict]:
    doc = frappe.get_doc("TC Ticket", ticket)
    eff = "state='Active' and (valid_from is null or valid_from <= curdate()) and (valid_to is null or valid_to >= curdate())"
    params = {"o": doc.responsible_org, "s": doc.responsible_unit_scope or "", "q": f"%{(search or '').strip()}%", "lim": limit}
    return frappe.db.sql(
        f"""select p.name, p.full_name from `tabTC Person` p join `tabUser` u on u.name=p.user and u.enabled=1
            where p.status='Active' and p.identity_state='Verified' and p.full_name like %(q)s
              and (exists(select 1 from `tabTC Organisation Membership` m where m.person=p.name and m.organisation=%(o)s and m.{eff})
                or exists(select 1 from `tabTC Unit Membership` um where um.person=p.name and um.unit_scope=%(s)s and um.{eff}))
              and not exists(select 1 from `tabTC Ticket Participant` x where x.ticket=%(t)s and x.person=p.name
                             and x.state='Active' and x.participant_role='Excluded (Conflict)')
            order by p.full_name limit %(lim)s""",
        {**params, "t": ticket},
        as_dict=True,
    )


def _validate_assignee(person: str, doc, kinds: set, allow_cross_org: bool):
    if not person or not person_is_active(person):
        throw(TCValidationError, "The selected assignee is not an active, verified person.", field="owner")
    if frappe.db.exists("TC Ticket Participant", {"ticket": doc.name, "person": person, "state": "Active", "participant_role": "Excluded (Conflict)"}):
        throw(TCForbidden, "That person is excluded from this ticket because of a recorded conflict.", field="owner")
    if person_in_pool(person, doc.responsible_org, doc.responsible_unit_scope):
        return
    if allow_cross_org and "Ticket Manager" in kinds:
        return
    throw(
        TCForbidden,
        "That person is outside the responsible organisation/unit. Cross-organisation assignment needs explicit manager authority.",
        field="owner",
    )


# ------------------------------------------------------------------------- create
def create_ticket(data: dict, request_key: str | None = None) -> dict:
    return run_idempotent("create", request_key, data, lambda: _create_ticket(data))


def _create_ticket(data: dict) -> dict:
    ctx = _ctx()
    subject = " ".join((data.get("subject") or "").split())
    if not subject:
        throw(TCValidationError, "A subject is required.", field="subject")
    check_len(subject, "subject", MAX_SUBJECT)
    description = clean_html(data.get("description") or "")
    check_len(description, "description", config.get_int("max_description_chars"))

    ttype = data.get("ticket_type")
    if not ttype or not frappe.db.exists("TC Ticket Type", {"name": ttype, "is_active": 1}):
        throw(TCValidationError, "Select an active ticket type.", field="ticket_type")
    version = frappe.db.get_value("TC Ticket Type", ttype, "current_version")
    if not version:
        throw(TCValidationError, "This ticket type has no published version.", field="ticket_type")
    tv = frappe.get_doc("TC Ticket Type Version", f"{ttype}-S{version}")
    wf = engine.load(tv.workflow)

    requesting_org = data.get("requesting_org")
    if requesting_org:
        if requesting_org not in ctx.org_ids:
            throw(TCForbidden, "You can only raise tickets on behalf of organisations you actively belong to.", field="requesting_org")
    elif len(ctx.org_ids) == 1:
        requesting_org = next(iter(ctx.org_ids))
    elif ctx.org_ids:
        requesting_org = frappe.db.get_value(
            "TC Organisation Membership", {"person": ctx.person, "membership_type": "Primary", "state": "Active"}, "organisation"
        ) or sorted(ctx.org_ids)[0]

    responsible_org = data.get("responsible_org") or requesting_org
    if not responsible_org or not frappe.db.get_value("TC Organisation", responsible_org, "is_active"):
        throw(TCValidationError, "Choose an active responsible organisation.", field="responsible_org")
    scope = data.get("responsible_unit_scope")
    if scope:
        s = frappe.db.get_value("TC Unit Scope", scope, ["organisation", "is_active"], as_dict=True)
        if not s or not s.is_active or s.organisation != responsible_org:
            throw(TCValidationError, "That queue does not belong to the responsible organisation.", field="responsible_unit_scope")

    project = data.get("project")
    ext_org = data.get("external_organisation")
    if project:
        p = frappe.db.get_value("TC Project", project, ["responsible_organisation", "external_organisation"], as_dict=True)
        if not p:
            throw(TCValidationError, "Unknown project.", field="project")
        if project not in ctx.member_projects and p.responsible_organisation not in ctx.org_ids:
            throw(TCForbidden, "You are not a member of that project.", field="project")
        ext_org = p.external_organisation or ext_org
    if ext_org and not frappe.db.exists("TC External Organisation", {"name": ext_org, "status": "Active"}):
        throw(TCValidationError, "Unknown or inactive external organisation.", field="external_organisation")

    priority = data.get("priority") or tv.default_priority or config.default_priority()
    if not priority or not frappe.db.exists("TC Priority", {"name": priority, "is_active": 1}):
        throw(TCValidationError, "Choose an active priority.", field="priority")
    visibility = data.get("visibility") or tv.default_visibility or "Unit"
    if visibility not in VISIBILITY_ORDER:
        throw(TCValidationError, "Unknown visibility.", field="visibility")
    if VISIBILITY_ORDER.index(visibility) < VISIBILITY_ORDER.index(tv.default_visibility or "Unit"):
        throw(TCValidationError, "Visibility can be narrowed from the type default but not widened.", field="visibility")
    if tv.requires_acceptance_criteria and not (data.get("acceptance_criteria") or "").strip():
        throw(TCValidationError, "Acceptance criteria are required for this ticket type.", field="acceptance_criteria")
    custom = validate_custom_fields(tv, data.get("custom_fields"))
    due = get_datetime(data["current_due_at"]) if data.get("current_due_at") else None
    complexity = str(data.get("complexity") or "")
    if complexity not in ("", "1", "2", "3", "4", "5"):
        throw(TCValidationError, "Complexity must be 1-5.", field="complexity")

    parent = data.get("parent_ticket")
    parent_doc = None
    if parent:
        _visible(ctx, parent)
        parent_doc = frappe.get_doc("TC Ticket", parent, for_update=True)
        if not ({"Ticket Manager", "Accountable Owner"} & actor_kinds(ctx, parent_doc)):
            throw(TCForbidden, "Only the owner or a manager of the parent ticket can add child tickets.", field="parent_ticket")
        _require_open(parent_doc)

    initial = wf.initial
    doc = frappe.get_doc(
        {
            "doctype": "TC Ticket",
            "subject": subject,
            "description": description,
            "ticket_type": ttype,
            "type_version": int(version),
            "workflow": tv.workflow,
            "source_channel": data.get("source_channel") if data.get("source_channel") in ("Web", "Email", "Slack", "API", "Portal", "System") else "Web",
            "status": initial.key,
            "state_group": initial.group,
            "lifecycle_segment": 1,
            "version": 1,
            "event_seq": 0,
            "requester": ctx.person,
            "requesting_org": requesting_org,
            "responsible_org": responsible_org,
            "responsible_unit_scope": scope,
            "region": data.get("region"),
            "external_organisation": ext_org,
            "project": project,
            "priority": priority,
            "complexity": complexity,
            "estimated_effort_hours": data.get("estimated_effort_hours"),
            "original_due_at": due,
            "current_due_at": due,
            "acceptance_criteria": (data.get("acceptance_criteria") or "").strip() or None,
            "visibility": visibility,
            "client_visible": 0,
            "custom_fields_json": json.dumps(custom, sort_keys=True) if custom else None,
        }
    )
    doc.flags.ignore_permissions = True
    with service_write():
        doc.insert()
    events.append_event(doc, "created", ctx.person, to_status=doc.status, payload={"ticket_type": ttype, "type_version": int(version)})

    if parent:
        _add_relationship_locked(ctx, parent_doc, doc.name, "parent_of", bool(data.get("parent_mandatory", True)), None, internal=True)

    if data.get("submit", True):
        _apply_transition(ctx, doc, "submit", expected_version=doc.version)
        doc.reload()
    return _summary(doc)


# --------------------------------------------------------------------- transitions
def transition(ticket, action_key, expected_version, *, reason=None, evidence=None, owner=None,
               assignees=None, allow_cross_org=False, request_key=None) -> dict:
    payload = {"ticket": ticket, "action": action_key, "v": expected_version, "reason": reason, "evidence": evidence,
               "owner": owner, "assignees": assignees, "x": allow_cross_org}
    return run_idempotent(
        "transition", request_key, payload,
        lambda: _transition(ticket, action_key, expected_version, reason, evidence, owner, assignees, allow_cross_org),
    )


def assign(ticket, owner, expected_version, *, reason=None, assignees=None, allow_cross_org=False, request_key=None) -> dict:
    """Assign / reassign / transfer: resolved to whichever workflow action carries the Assign Owner effect."""
    return transition(ticket, "@assign", expected_version, reason=reason, owner=owner, assignees=assignees,
                      allow_cross_org=allow_cross_org, request_key=request_key)


def _transition(ticket, action_key, expected_version, reason, evidence, owner, assignees, allow_cross_org) -> dict:
    ctx = _ctx()
    _visible(ctx, ticket)
    doc = _lock(ticket)
    _check_version(doc, expected_version)
    _apply_transition(ctx, doc, action_key, expected_version, reason=reason, evidence=evidence, owner=owner,
                      assignees=assignees, allow_cross_org=allow_cross_org)
    doc.reload()
    return _summary(doc)


def available_actions(ctx, doc) -> list[dict]:
    """Static, UI-facing view of what the caller could attempt. The server re-validates on execution."""
    wf = engine.load(doc.workflow)
    kinds = actor_kinds(ctx, doc)
    out = []
    for t in wf.from_state(doc.status):
        if not (kinds & t.allowed_actors):
            continue
        if t.effect in ("Record Approval", "Record Rework") and "Approver" not in kinds and "Reviewer" not in kinds:
            continue
        if t.effect == "Accept Assignment" and not frappe.db.exists(
            "TC Ticket Assignment", {"ticket": doc.name, "person": ctx.person, "assignment_role": "Owner", "state": "Pending Acceptance"}
        ):
            continue
        out.append(
            {
                "action_key": t.action_key, "label": t.label, "to_state": t.to_state,
                "to_label": wf.states[t.to_state].label, "requires_reason": t.requires_reason,
                "requires_evidence": t.requires_evidence, "needs_owner": t.effect == "Assign Owner",
            }
        )
    return out


def _apply_transition(ctx, doc, action_key, expected_version, *, reason=None, evidence=None, owner=None,
                      assignees=None, allow_cross_org=False):
    wf = engine.load(doc.workflow)
    kinds = actor_kinds(ctx, doc)
    if action_key == "@assign":
        cands = [t for t in wf.from_state(doc.status) if t.effect == "Assign Owner"]
        tr = next((t for t in cands if kinds & t.allowed_actors), cands[0] if cands else None)
    else:
        tr = wf.find(action_key, doc.status)
    if not tr:
        throw(TCInvalidTransition, f"'{action_key.lstrip('@')}' is not possible from the current state.", ticket=doc.name, status=doc.status)
    if not (kinds & tr.allowed_actors):
        throw(TCForbidden, "You are not permitted to perform this action on this ticket.", ticket=doc.name, action=tr.action_key)

    reason = _reason(reason, tr.requires_reason)
    evidence = (evidence or "").strip()
    if tr.requires_evidence and not evidence:
        throw(TCValidationError, "Evidence / a resolution note is required for this action.", field="evidence")
    check_len(evidence, "evidence", config.get_int("max_body_chars"))
    if tr.separation_of_duties and ctx.person in ({doc.accountable_owner} | _active_assignee_ids(doc.name)):
        throw(TCForbidden, "Separation of duties: you cannot decide on work you own or are assigned to.", ticket=doc.name)
    if tr.requires_owner and not doc.accountable_owner:
        throw(TCInvalidTransition, "An accountable owner is required first.", ticket=doc.name)
    if tr.requires_children_done:
        _require_children_done(doc)
    if tr.requires_blockers_clear:
        _require_blockers_clear(doc)

    from_status, from_group = doc.status, doc.state_group
    had_first_response = bool(doc.first_response_at)
    now = utcnow()
    stay = False  # a recorded approval that does not complete the stage leaves the state unchanged

    if tr.effect == "Assign Owner":
        _effect_assign(ctx, doc, owner, assignees, reason, allow_cross_org, kinds, now)
    elif tr.effect == "Accept Assignment":
        _effect_accept(ctx, doc, now)
    elif tr.effect == "Decline Assignment":
        _effect_decline(ctx, doc, now)
    elif tr.effect == "Request Review":
        doc.resolution_note = evidence
        _effect_request_review(ctx, doc, now)
    elif tr.effect == "Record Approval":
        stay = _effect_approve(ctx, doc, reason, now)
    elif tr.effect == "Record Rework":
        _effect_rework(ctx, doc, reason, now)

    to = wf.states[tr.to_state]
    if not stay:
        doc.status, doc.state_group = to.key, to.group
        if tr.starts_new_segment:
            doc.lifecycle_segment = cint(doc.lifecycle_segment) + 1
            doc.resolved_at = doc.closed_at = doc.review_submitted_at = None
            doc.closure_reason = None
        if tr.stamp_field:
            setattr(doc, tr.stamp_field, now)
        if to.group in ("Closed",):
            doc.closure_reason = "Completed"
        elif to.group in ("Cancelled", "Rejected", "Duplicate"):
            doc.closure_reason = to.group
        sla.on_transition(doc, from_group, to.group, now, reason, tr.starts_new_segment)
    if doc.first_response_at and not had_first_response:
        sla.on_first_response(doc, now)
    _bump(doc)
    _save(doc)
    events.append_event(
        doc,
        "transition" if not stay else "approval_recorded",
        ctx.person,
        from_status=from_status,
        to_status=doc.status,
        reason=reason,
        payload={
            "action_key": tr.action_key, "effect": tr.effect, "from_group": from_group, "to_group": doc.state_group,
            "owner": doc.accountable_owner if tr.effect == "Assign Owner" else None,
        },
    )


# ------------------------------------------------------------------------ effects
def _effect_assign(ctx, doc, owner, assignees, reason, allow_cross_org, kinds, now):
    _validate_assignee(owner, doc, kinds, allow_cross_org)
    for a in assignees or []:
        _validate_assignee(a, doc, kinds, allow_cross_org)
    with service_write():
        for row in _q_locked("select name from `tabTC Ticket Assignment` where ticket=%s and assignment_role='Owner' and state in ('Pending Acceptance','Accepted')", doc.name):
            frappe.db.set_value("TC Ticket Assignment", row.name, {"state": "Ended", "ended_at": now, "owner_slot": None}, update_modified=False)
        frappe.get_doc(
            {
                "doctype": "TC Ticket Assignment", "ticket": doc.name, "assignment_role": "Owner", "target_kind": "Person",
                "person": owner, "state": "Pending Acceptance", "lifecycle_segment": doc.lifecycle_segment,
                "assigned_by": ctx.person, "assigned_at": now, "reason": reason, "owner_slot": doc.name,
            }
        ).insert(ignore_permissions=True)
        existing = _active_assignee_ids(doc.name)
        for a in dict.fromkeys(assignees or []):
            if a == owner or a in existing:
                continue
            frappe.get_doc(
                {
                    "doctype": "TC Ticket Assignment", "ticket": doc.name, "assignment_role": "Assignee", "target_kind": "Person",
                    "person": a, "state": "Accepted", "lifecycle_segment": doc.lifecycle_segment, "assigned_by": ctx.person,
                    "assigned_at": now, "accepted_at": now, "reason": reason,
                }
            ).insert(ignore_permissions=True)
    doc.accountable_owner = owner


def _effect_accept(ctx, doc, now):
    row = _q_locked(
        "select name from `tabTC Ticket Assignment` where ticket=%s and assignment_role='Owner' and person=%s and state='Pending Acceptance'",
        (doc.name, ctx.person),
    )
    if not row:
        throw(TCForbidden, "There is no pending assignment for you on this ticket.", ticket=doc.name)
    frappe.db.set_value("TC Ticket Assignment", row[0].name, {"state": "Accepted", "accepted_at": now}, update_modified=False)
    doc.accepted_at = doc.accepted_at or now
    doc.started_at = doc.started_at or now
    if doc.requester != ctx.person:
        doc.first_response_at = doc.first_response_at or now


def _effect_decline(ctx, doc, now):
    rows = _q_locked(
        "select name from `tabTC Ticket Assignment` where ticket=%s and assignment_role='Owner' and person=%s and state in ('Pending Acceptance','Accepted')",
        (doc.name, ctx.person),
    )
    for r in rows:
        frappe.db.set_value("TC Ticket Assignment", r.name, {"state": "Declined", "ended_at": now, "owner_slot": None}, update_modified=False)
    doc.accountable_owner = None


def _effect_request_review(ctx, doc, now):
    with service_write():
        for r in _q_locked("select name from `tabTC Ticket Approval` where ticket=%s and state='Pending'", doc.name):
            frappe.db.set_value("TC Ticket Approval", r.name, "state", "Cancelled", update_modified=False)
        doers = {doc.accountable_owner} | _active_assignee_ids(doc.name)
        reviewers = [
            r.person
            for r in _q_locked(
                "select distinct person from `tabTC Ticket Participant` where ticket=%s and state='Active' and participant_role in ('Reviewer','Approver','Client Reviewer')", doc.name
            )
            if r.person not in doers
        ]
        if not reviewers:
            if doc.requester in doers:
                throw(TCValidationError, "No eligible reviewer: add a reviewer who is not working on this ticket.", ticket=doc.name)
            reviewers = [doc.requester]
        for rv in reviewers:
            frappe.get_doc(
                {
                    "doctype": "TC Ticket Approval", "ticket": doc.name, "stage": "Review", "approver": rv, "state": "Pending",
                    "lifecycle_segment": doc.lifecycle_segment, "requested_at": now, "requested_by": ctx.person,
                }
            ).insert(ignore_permissions=True)


def _my_pending_approval(ctx, doc):
    rows = _q_locked(
        "select name, approver from `tabTC Ticket Approval` where ticket=%s and state='Pending' and lifecycle_segment=%s and approver=%s",
        (doc.name, doc.lifecycle_segment, ctx.person),
    )
    if rows:
        return rows[0]
    deleg = _delegated_approver_rows(ctx, doc)
    return frappe._dict(name=deleg[0].name) if deleg else None


def _effect_approve(ctx, doc, reason, now) -> bool:
    mine = _my_pending_approval(ctx, doc)
    if not mine:
        throw(TCForbidden, "You have no pending approval on this ticket.", ticket=doc.name)
    frappe.db.set_value("TC Ticket Approval", mine.name, {"state": "Approved", "decided_at": now, "decision_reason": reason}, update_modified=False)
    remaining = _q_locked(
        "select name from `tabTC Ticket Approval` where ticket=%s and state='Pending' and lifecycle_segment=%s", (doc.name, doc.lifecycle_segment)
    )
    return bool(remaining)


def _effect_rework(ctx, doc, reason, now):
    mine = _my_pending_approval(ctx, doc)
    if not mine:
        throw(TCForbidden, "You have no pending approval on this ticket.", ticket=doc.name)
    frappe.db.set_value("TC Ticket Approval", mine.name, {"state": "Rework Requested", "decided_at": now, "decision_reason": reason}, update_modified=False)
    for r in _q_locked("select name from `tabTC Ticket Approval` where ticket=%s and state='Pending'", doc.name):
        frappe.db.set_value("TC Ticket Approval", r.name, "state", "Cancelled", update_modified=False)


# ----------------------------------------------------------- dependencies / guards
def _require_children_done(doc):
    rows = _q_locked(
        """select r.related_ticket, t.state_group from `tabTC Ticket Relationship` r join `tabTC Ticket` t on t.name = r.related_ticket
           where r.ticket=%s and r.relation_type='parent_of' and r.is_mandatory=1 and ifnull(r.is_waived,0)=0""",
        doc.name,
    )
    open_children = [r.related_ticket for r in rows if r.state_group not in ("Resolved", "Closed")]
    if open_children:
        throw(
            TCInvalidTransition,
            "Mandatory child tickets are not yet resolved. Resolve them or record an authorised waiver.",
            ticket=doc.name, open_children=open_children[:20],
        )


def _require_blockers_clear(doc):
    rows = _q_locked(
        """select r.ticket, t.state_group from `tabTC Ticket Relationship` r join `tabTC Ticket` t on t.name = r.ticket
           where r.related_ticket=%s and r.relation_type='blocks' and r.is_mandatory=1 and ifnull(r.is_waived,0)=0""",
        doc.name,
    )
    open_blockers = [r.ticket for r in rows if r.state_group not in ("Resolved", "Closed")]
    if open_blockers:
        throw(TCInvalidTransition, "This ticket is still blocked by unresolved dependencies.", ticket=doc.name, blockers=open_blockers[:20])


# -------------------------------------------------------------------- relationships
HIERARCHICAL = ("parent_of", "blocks")
RELATIONS = ("parent_of", "blocks", "relates_to", "duplicates", "derived_from")


def add_relationship(ticket, target, relation, expected_version, *, mandatory=True) -> dict:
    ctx = _ctx()
    _visible(ctx, ticket)
    _visible(ctx, target)  # you cannot link to what you cannot see
    doc = _lock(ticket)
    _check_version(doc, expected_version)
    return _add_relationship_locked(ctx, doc, target, relation, mandatory, expected_version)


def _add_relationship_locked(ctx, doc, target, relation, mandatory, expected_version, internal=False):
    if relation not in RELATIONS:
        throw(TCValidationError, f"Relation must be one of {', '.join(RELATIONS)}.", field="relation")
    if expected_version is not None and not internal:
        _check_version(doc, expected_version)
    if not internal:
        kinds = actor_kinds(ctx, doc)
        if not ({"Ticket Manager", "Accountable Owner"} & kinds):
            throw(TCForbidden, "Only the owner or a manager can change a ticket's relationships.", ticket=doc.name)
    _require_open(doc)
    if doc.name == target:
        throw(TCValidationError, "A ticket cannot be related to itself.", field="target")
    if not frappe.db.exists("TC Ticket", target):
        throw(TCNotFound, "Ticket not found.", ticket=target)
    key = f"{doc.name}|{target}|{relation}"
    if frappe.db.exists("TC Ticket Relationship", {"relationship_key": key}):
        throw(TCValidationError, "That relationship already exists.", field="relation")
    if relation in HIERARCHICAL:
        if _path_exists(target, doc.name, relation):
            throw(TCValidationError, "That relationship would create a loop.", field="relation")
    if relation == "parent_of" and frappe.db.exists("TC Ticket Relationship", {"related_ticket": target, "relation_type": "parent_of"}):
        throw(TCValidationError, "That ticket already has a parent.", field="target")
    with service_write():
        rel = frappe.get_doc(
            {
                "doctype": "TC Ticket Relationship", "ticket": doc.name, "related_ticket": target, "relation_type": relation,
                "is_mandatory": 1 if mandatory else 0, "created_by_person": ctx.person, "relationship_key": key,
            }
        ).insert(ignore_permissions=True)
    _bump(doc)
    _save(doc)
    events.append_event(doc, "relationship_added", ctx.person, payload={"relation": relation, "target": target, "mandatory": bool(mandatory)})
    return {**_summary(doc), "relationship": rel.name}


def _path_exists(start: str, goal: str, relation: str) -> bool:
    """Is `goal` reachable from `start` following `relation` edges? (cycle prevention)"""
    seen, stack = set(), [start]
    while stack:
        n = stack.pop()
        if n == goal:
            return True
        if n in seen:
            continue
        seen.add(n)
        stack.extend(r[0] for r in frappe.db.sql("select related_ticket from `tabTC Ticket Relationship` where ticket=%s and relation_type=%s", (n, relation)))
    return False


def waive_relationship(relationship, reason, expected_version) -> dict:
    """Authorised exception: a mandatory child/dependency is waived with a recorded reason."""
    ctx = _ctx()
    rel = frappe.db.get_value("TC Ticket Relationship", relationship, ["ticket", "related_ticket", "relation_type"], as_dict=True)
    if not rel:
        throw(TCNotFound, "Relationship not found.")
    # the ticket whose closure is gated: parent for parent_of, the blocked ticket for blocks
    gated = rel.ticket if rel.relation_type == "parent_of" else rel.related_ticket
    _visible(ctx, gated)
    doc = _lock(gated)
    _check_version(doc, expected_version)
    if not access.can_manage_ticket(ctx, gated):
        throw(TCForbidden, "Only a manager with authority over this ticket can waive a dependency.", ticket=gated)
    reason = _reason(reason, True, "A waiver reason")
    with service_write():
        frappe.db.set_value("TC Ticket Relationship", relationship, {"is_waived": 1, "waiver_reason": reason, "waived_by": ctx.person}, update_modified=False)
    _bump(doc)
    _save(doc)
    events.append_event(doc, "relationship_waived", ctx.person, reason=reason, payload={"relationship": relationship, "relation": rel.relation_type})
    return _summary(doc)


# ---------------------------------------------------------- administrative actions
def revise_deadline(ticket, new_due_at, reason, expected_version) -> dict:
    """Approved deadline change: the original commitment is preserved, the change is evented with reason."""
    ctx = _ctx()
    _visible(ctx, ticket)
    doc = _lock(ticket)
    _check_version(doc, expected_version)
    _require_open(doc)
    if not access.can_manage_ticket(ctx, ticket):
        throw(TCForbidden, "Only a manager with authority over this ticket can revise its deadline.", ticket=ticket)
    reason = _reason(reason, True, "A reason for the deadline change")
    if not new_due_at:
        throw(TCValidationError, "A new due date is required.", field="new_due_at")
    old, new = doc.current_due_at, get_datetime(new_due_at)
    if not doc.original_due_at:
        doc.original_due_at = old or new
    doc.current_due_at = new
    _bump(doc)
    _save(doc)
    events.append_event(doc, "deadline_revised", ctx.person, reason=reason,
                        payload={"from": str(old) if old else None, "to": str(new), "original": str(doc.original_due_at)})
    return _summary(doc)


def route_to_queue(ticket, unit_scope, reason, expected_version) -> dict:
    """Queue assignment is separate from individual assignment."""
    ctx = _ctx()
    _visible(ctx, ticket)
    doc = _lock(ticket)
    _check_version(doc, expected_version)
    _require_open(doc)
    if not access.can_manage_ticket(ctx, ticket):
        throw(TCForbidden, "Only a manager with authority over this ticket can route it.", ticket=ticket)
    s = frappe.db.get_value("TC Unit Scope", unit_scope, ["organisation", "is_active"], as_dict=True)
    if not s or not s.is_active:
        throw(TCValidationError, "Unknown or inactive queue.", field="unit_scope")
    reason = _reason(reason, True, "A routing reason")
    before = {"org": doc.responsible_org, "scope": doc.responsible_unit_scope}
    doc.responsible_org, doc.responsible_unit_scope = s.organisation, unit_scope
    _bump(doc)
    _save(doc)
    events.append_event(doc, "routed", ctx.person, reason=reason, payload={"from": before, "to": {"org": s.organisation, "scope": unit_scope}})
    return _summary(doc)


def set_client_visibility(ticket, visible: bool, reason, expected_version) -> dict:
    """Publication to a client portal is an explicit, authorised, audited action - never automatic."""
    ctx = _ctx()
    _visible(ctx, ticket)
    doc = _lock(ticket)
    _check_version(doc, expected_version)
    _require_open(doc)
    if not access.can_manage_ticket(ctx, ticket):
        throw(TCForbidden, "Only a manager with authority over this ticket can publish it to a client.", ticket=ticket)
    if visible:
        tv = frappe.get_doc("TC Ticket Type Version", f"{doc.ticket_type}-S{doc.type_version}")
        if not tv.allows_client_visibility:
            throw(TCValidationError, "This ticket type cannot be published to clients.", field="client_visible")
        if not doc.external_organisation:
            throw(TCValidationError, "Link the ticket to an external organisation before publishing it.", field="external_organisation")
    reason = _reason(reason, True, "A reason")
    doc.client_visible = 1 if visible else 0
    _bump(doc)
    _save(doc)
    events.append_event(doc, "client_visibility_changed", ctx.person, reason=reason, payload={"client_visible": bool(visible)})
    return _summary(doc)


# --------------------------------------------------------------------- participants
def add_participant(ticket, person, role, reason, expected_version) -> dict:
    ctx = _ctx()
    if role not in PARTICIPANT_ROLES:
        throw(TCValidationError, f"Role must be one of {', '.join(PARTICIPANT_ROLES)}.", field="role")
    _visible(ctx, ticket)
    doc = _lock(ticket)
    _check_version(doc, expected_version)
    _require_open(doc)
    kinds = actor_kinds(ctx, doc)
    allowed = {"Ticket Manager"} | ({"Accountable Owner"} if role in ("Contributor", "Watcher") else set())
    if not (kinds & allowed):
        throw(TCForbidden, "You cannot add that kind of participant.", ticket=ticket)
    if not person_is_active(person):
        throw(TCValidationError, "The selected person is not active and verified.", field="person")
    if role == "Client Reviewer":
        client_user = frappe.db.get_value("TC Person", person, "user")
        if not doc.client_visible or not access.can_view_ticket_as_client(access.get_context(client_user), doc.name):
            throw(TCValidationError, "A client reviewer must be a client member who can already see this published ticket.", field="person")
    if role == "Excluded (Conflict)" and person in ({doc.accountable_owner, doc.requester} | _active_assignee_ids(doc.name)):
        throw(TCValidationError, "Remove this person from the ticket's work before recording a conflict exclusion.", field="person")
    reason = _reason(reason, role == "Excluded (Conflict)", "A reason")
    key = f"{doc.name}|{person}|{role}"
    existing = frappe.db.get_value("TC Ticket Participant", {"participant_key": key}, ["name", "state"], as_dict=True)
    with service_write():
        if existing:
            frappe.db.set_value("TC Ticket Participant", existing.name, "state", "Active", update_modified=False)
        else:
            frappe.get_doc(
                {"doctype": "TC Ticket Participant", "ticket": doc.name, "person": person, "participant_role": role, "state": "Active",
                 "added_by": ctx.person, "reason": reason, "participant_key": key}
            ).insert(ignore_permissions=True)
    _bump(doc)
    _save(doc)
    events.append_event(doc, "participant_added", ctx.person, reason=reason, payload={"person": person, "role": role}, notify=role != "Excluded (Conflict)")
    return _summary(doc)


def remove_participant(ticket, person, role, expected_version) -> dict:
    ctx = _ctx()
    _visible(ctx, ticket)
    doc = _lock(ticket)
    _check_version(doc, expected_version)
    kinds = actor_kinds(ctx, doc)
    if "Ticket Manager" not in kinds and not ("Accountable Owner" in kinds and role in ("Contributor", "Watcher")):
        throw(TCForbidden, "You cannot remove that participant.", ticket=ticket)
    key = f"{doc.name}|{person}|{role}"
    name = frappe.db.get_value("TC Ticket Participant", {"participant_key": key, "state": "Active"}, "name")
    if not name:
        throw(TCNotFound, "Participant not found.")
    frappe.db.set_value("TC Ticket Participant", name, "state", "Removed", update_modified=False)
    _bump(doc)
    _save(doc)
    events.append_event(doc, "participant_removed", ctx.person, payload={"person": person, "role": role}, notify=False)
    return _summary(doc)


# ------------------------------------------------------------------------ comments
def add_comment(ticket, body, visibility="Internal", request_key=None) -> dict:
    return run_idempotent(
        "comment", request_key, {"t": ticket, "b": body, "v": visibility}, lambda: _add_comment(ticket, body, visibility, request_key)
    )


def _add_comment(ticket, body, visibility, request_key) -> dict:
    ctx = _ctx()
    _visible(ctx, ticket)
    if visibility not in ("Internal", "External"):
        throw(TCValidationError, "Visibility must be Internal or External.", field="visibility")
    body = clean_html((body or "").strip())
    if not body:
        throw(TCValidationError, "A comment cannot be empty.", field="body")
    check_len(body, "body", config.get_int("max_body_chars"))
    doc = _lock(ticket)
    _require_open(doc)
    kinds = actor_kinds(ctx, doc)
    contributor = bool(frappe.db.exists("TC Ticket Participant", {"ticket": ticket, "person": ctx.person, "state": "Active", "participant_role": "Contributor"}))
    if not (kinds or contributor):
        throw(TCForbidden, "Viewing a ticket does not allow commenting on it.", ticket=ticket)
    if visibility == "External" and not doc.client_visible:
        throw(TCValidationError, "External comments are only possible on tickets published to the client.", field="visibility")
    with service_write():
        c = frappe.get_doc(
            {"doctype": "TC Ticket Comment", "ticket": ticket, "author": ctx.person, "visibility": visibility, "body": body,
             "request_key": f"{frappe.session.user}|{request_key}" if request_key else None}
        ).insert(ignore_permissions=True)
    if ctx.person != doc.requester and not doc.first_response_at:
        doc.first_response_at = utcnow()
        frappe.db.set_value("TC Ticket", ticket, "first_response_at", doc.first_response_at, update_modified=False)
        sla.on_first_response(doc, doc.first_response_at)
    # comments do not advance the state version: they must not invalidate other users' pending actions
    events.append_event(doc, "comment_added", ctx.person, payload={"comment": c.name, "visibility": visibility})
    return {**_summary(doc), "comment": c.name}


# ------------------------------------------------------------------- client portal
CLIENT_EFFECTS = ("Record Approval", "Record Rework")  # clients may only take review decisions


def _client_ctx() -> access.AccessContext:
    ctx = access.get_context()
    if not ctx.is_client:
        throw(TCForbidden, "Client portal access is required.")
    return ctx


def _client_visible(ctx, ticket: str):
    if not ticket or not access.can_view_ticket_as_client(ctx, ticket):
        throw(TCNotFound, "Ticket not found.", ticket=ticket)


def client_create_ticket(data: dict, request_key: str | None = None) -> dict:
    return run_idempotent("client_create", request_key, data, lambda: _client_create_ticket(data))


def _client_create_ticket(data: dict) -> dict:
    """A client raises a request inside a project they are explicitly scoped to. Routing,
    visibility and priority are decided by configuration, not by the client."""
    ctx = _client_ctx()
    subject = " ".join((data.get("subject") or "").split())
    if not subject:
        throw(TCValidationError, "A subject is required.", field="subject")
    check_len(subject, "subject", MAX_SUBJECT)
    description = clean_html(data.get("description") or "")
    check_len(description, "description", config.get_int("max_description_chars"))
    project = data.get("project")
    p = frappe.db.get_value("TC Project", project, ["responsible_organisation", "external_organisation", "status"], as_dict=True) if project else None
    scoped = p and any(cs.external_organisation == p.external_organisation and (cs.all_projects or project in cs.projects) for cs in ctx.client_scopes)
    if not scoped:
        throw(TCForbidden, "You can only raise requests for projects you have access to.", field="project")
    ttype = data.get("ticket_type")
    version = frappe.db.get_value("TC Ticket Type", {"name": ttype, "is_active": 1}, "current_version") if ttype else None
    tv = frappe.get_doc("TC Ticket Type Version", f"{ttype}-S{version}") if version else None
    if not tv or not tv.allows_client_visibility:
        throw(TCValidationError, "That request type is not available in the portal.", field="ticket_type")
    custom = validate_custom_fields(tv, data.get("custom_fields"))
    wf = engine.load(tv.workflow)
    doc = frappe.get_doc(
        {
            "doctype": "TC Ticket", "subject": subject, "description": description, "ticket_type": ttype, "type_version": int(version),
            "workflow": tv.workflow, "source_channel": "Portal", "status": wf.initial.key, "state_group": wf.initial.group,
            "lifecycle_segment": 1, "version": 1, "event_seq": 0, "requester": ctx.person, "responsible_org": p.responsible_organisation,
            "external_organisation": p.external_organisation, "project": project, "priority": tv.default_priority or config.default_priority(),
            "visibility": "Project", "client_visible": 1, "custom_fields_json": json.dumps(custom, sort_keys=True) if custom else None,
        }
    )
    doc.flags.ignore_permissions = True
    with service_write():
        doc.insert()
    events.append_event(doc, "created", ctx.person, to_status=doc.status, payload={"ticket_type": ttype, "source": "portal"})
    _apply_transition(ctx, doc, "submit", expected_version=doc.version)
    doc.reload()
    return _summary(doc)


def client_add_comment(ticket, body, request_key=None) -> dict:
    return run_idempotent("client_comment", request_key, {"t": ticket, "b": body}, lambda: _client_add_comment(ticket, body, request_key))


def _client_add_comment(ticket, body, request_key) -> dict:
    ctx = _client_ctx()
    _client_visible(ctx, ticket)
    body = clean_html((body or "").strip())
    if not body:
        throw(TCValidationError, "A comment cannot be empty.", field="body")
    check_len(body, "body", config.get_int("max_body_chars"))
    doc = _lock(ticket)
    _require_open(doc)
    with service_write():
        c = frappe.get_doc(
            {"doctype": "TC Ticket Comment", "ticket": ticket, "author": ctx.person, "visibility": "External", "body": body,
             "request_key": f"{frappe.session.user}|{request_key}" if request_key else None}
        ).insert(ignore_permissions=True)
    events.append_event(doc, "comment_added", ctx.person, payload={"comment": c.name, "visibility": "External", "source": "portal"})
    return {"ticket": ticket, "comment": c.name}


def client_decide(ticket, action, expected_version, reason=None) -> dict:
    """A client reviewer approves a deliverable or asks for rework (only with a pending approval)."""
    ctx = _client_ctx()
    _client_visible(ctx, ticket)
    doc = _lock(ticket)
    tr = engine.load(doc.workflow).find(action, doc.status)
    if not tr or tr.effect not in CLIENT_EFFECTS:
        throw(TCForbidden, "That action is not available in the portal.")
    _check_version(doc, expected_version)
    _apply_transition(ctx, doc, action, expected_version, reason=reason)
    doc.reload()
    return _summary(doc)
