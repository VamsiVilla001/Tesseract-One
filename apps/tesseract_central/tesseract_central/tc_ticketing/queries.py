"""Read side: every query is constrained by the same scope predicate as the permission hooks
(access.ticket_scope_sql). Counts, search, autocomplete and export reuse `_where`, so a user can
never learn about a ticket through any of them that the primary list would not show."""
from __future__ import annotations

import json
import re

import frappe
from frappe.utils import cint

from tesseract_central.permissions import access
from tesseract_central.tc_ticketing import attachments, metrics, service, sla
from tesseract_central.tc_workflows import engine
from tesseract_central.utils import config
from tesseract_central.utils.common import TCForbidden, TCNotFound, TCValidationError, clamp_page, throw

LIST_COLUMNS = (
    "t.name, t.subject, t.status, t.state_group, t.priority, t.ticket_type, t.version, t.visibility, t.client_visible, "
    "t.responsible_org, t.responsible_unit_scope, t.requesting_org, t.project, t.external_organisation, "
    "t.requester, t.accountable_owner, t.current_due_at, t.original_due_at, t.modified, t.creation, t.lifecycle_segment, "
    "rq.full_name as requester_name, ow.full_name as owner_name, ty.type_label, pr.project_name, su.unit_label as queue_label"
)
LIST_JOINS = (
    "left join `tabTC Person` rq on rq.name = t.requester "
    "left join `tabTC Person` ow on ow.name = t.accountable_owner "
    "left join `tabTC Ticket Type` ty on ty.name = t.ticket_type "
    "left join `tabTC Project` pr on pr.name = t.project "
    "left join `tabTC Unit Scope` us on us.name = t.responsible_unit_scope "
    "left join `tabTC Organisation Unit` su on su.name = us.unit"
)
EXACT_FILTERS = (
    "status", "state_group", "priority", "ticket_type", "responsible_org", "responsible_unit_scope", "requesting_org",
    "project", "external_organisation", "accountable_owner", "requester", "visibility",
)
ORDERS = {
    "modified desc": "t.modified desc",
    "modified asc": "t.modified asc",
    "creation desc": "t.creation desc",
    "creation asc": "t.creation asc",
    "due asc": "(t.current_due_at is null), t.current_due_at asc",
    "due desc": "t.current_due_at desc",
    "priority desc": "(select pr2.rank from `tabTC Priority` pr2 where pr2.name = t.priority) desc, t.modified desc",
    "name desc": "t.name desc",
}
TERMINAL = ("Closed", "Cancelled", "Rejected", "Duplicate")


def _internal():
    ctx = access.get_context()
    if not ctx.internal:
        throw(TCForbidden, "You do not have access to Tesseract Central.")
    return ctx


def _like(value: str) -> str:
    return "%" + (value or "").replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _where(ctx, filters: dict | None, scope: str, search: str | None, active_org: str | None):
    clauses = [access.ticket_scope_sql(ctx, "t", active_org)]
    params: dict = {}
    filters = filters or {}
    for i, key in enumerate(EXACT_FILTERS):
        v = filters.get(key)
        if v in (None, ""):
            continue
        if isinstance(v, (list, tuple)):
            if len(v) > 20:
                throw(TCValidationError, f"Too many values for {key}.", field=key)
            ph = [f"%(f_{i}_{j})s" for j in range(len(v))]
            for j, item in enumerate(v):
                params[f"f_{i}_{j}"] = item
            clauses.append(f"t.{key} in ({', '.join(ph)})")
        else:
            params[f"f_{i}"] = v
            clauses.append(f"t.{key} = %(f_{i})s")
    for key, col, op in (("due_before", "current_due_at", "<="), ("due_after", "current_due_at", ">="),
                         ("created_before", "creation", "<="), ("created_after", "creation", ">=")):
        if filters.get(key):
            params[key] = filters[key]
            clauses.append(f"t.{col} {op} %({key})s")
    if filters.get("overdue"):
        clauses.append("(t.current_due_at < now() and t.state_group not in ('Resolved','Closed','Cancelled','Rejected','Duplicate'))")
    if filters.get("open_only"):
        clauses.append("t.state_group not in ('Resolved','Closed','Cancelled','Rejected','Duplicate')")

    params["me"] = ctx.person
    if scope == "mine":
        # Owner-only people (the common case) get a pure index range scan on
        # (accountable_owner, state_group, current_due_at); the OR form is only used when the
        # person also holds non-owner assignee rows.
        has_assignee_rows = frappe.db.sql(
            "select 1 from `tabTC Ticket Assignment` where person = %s and assignment_role = 'Assignee' "
            "and state in ('Pending Acceptance','Accepted') limit 1",
            ctx.person,
        )
        if has_assignee_rows:
            clauses.append(
                "(t.accountable_owner = %(me)s or t.name in (select sa.ticket from `tabTC Ticket Assignment` sa where sa.person = %(me)s "
                "and sa.assignment_role = 'Assignee' and sa.state in ('Pending Acceptance','Accepted')))"
            )
        else:
            clauses.append("t.accountable_owner = %(me)s")
        clauses.append("t.state_group in ('Draft','Open','Assigned','In Progress','Blocked','On Hold','Review','Resolved')")
    elif scope == "created":
        clauses.append("t.requester = %(me)s")
    elif scope == "review":
        clauses.append(
            "exists (select 1 from `tabTC Ticket Approval` ap where ap.ticket = t.name and ap.approver = %(me)s "
            "and ap.state = 'Pending' and ap.lifecycle_segment = t.lifecycle_segment)"
        )
    elif scope == "watching":
        clauses.append(
            "exists (select 1 from `tabTC Ticket Participant` wp where wp.ticket = t.name and wp.person = %(me)s "
            "and wp.state = 'Active' and wp.participant_role = 'Watcher')"
        )
    elif scope == "unassigned":
        clauses.append("(t.state_group = 'Open' and t.accountable_owner is null)")
    elif scope not in ("all", "", None):
        throw(TCValidationError, "Unknown scope.", field="scope")

    if search and search.strip():
        s = search.strip()[:100]
        tokens = re.findall(r"[0-9A-Za-z]+", s)
        if re.fullmatch(r"(?i)TC-\d+", s):
            params["qn"] = s.upper()
            clauses.append("t.name = %(qn)s")  # display key lookup
        elif tokens and all(len(tok) >= 3 for tok in tokens):
            # word-prefix search through the FULLTEXT index (O(matches), not O(visible rows)); tokens are alphanumeric only
            toks = tokens[:8]
            params["ft"] = " ".join([f"+{t}" for t in toks[:-1]] + [f"+{toks[-1]}*"])  # prefix only on the last word
            clauses.append("match(t.subject) against (%(ft)s in boolean mode)")
        else:  # very short terms are not indexed by InnoDB FULLTEXT: bounded LIKE fallback
            params["q"] = _like(s)
            clauses.append("t.subject like %(q)s")
    return " and ".join(clauses), params


def list_tickets(filters=None, scope="all", search=None, order_by="modified desc", page=1, limit=25, active_org=None) -> dict:
    ctx = _internal()
    org = access.active_org_for(ctx, active_org)
    where, params = _where(ctx, filters, scope, search, org)
    order = ORDERS.get(order_by or "modified desc")
    if not order:
        throw(TCValidationError, "Unknown sort order.", field="order_by")
    limit, page = clamp_page(limit), max(1, cint(page) or 1)
    cap = config.get_int("count_cap")
    # Capped count: exact below the configured cap, otherwise "N+" (a full count is O(visible rows)).
    total = frappe.db.sql(f"select count(*) from (select 1 from `tabTC Ticket` t where {where} limit {cap + 1}) c", params)[0][0]
    capped = total > cap
    total = min(total, cap)
    rows = frappe.db.sql(
        f"select {LIST_COLUMNS} from `tabTC Ticket` t {LIST_JOINS} where {where} order by {order} limit %(_limit)s offset %(_offset)s",
        {**params, "_limit": limit, "_offset": (page - 1) * limit},
        as_dict=True,
    )
    return {"rows": rows, "total": total, "total_capped": capped, "page": page, "limit": limit}


def export_rows(filters=None, scope="all", search=None, active_org=None, limit=None) -> list[dict]:
    """CSV export source: identical scope predicate as list, capped."""
    ctx = _internal()
    org = access.active_org_for(ctx, active_org)
    where, params = _where(ctx, filters, scope, search, org)
    return frappe.db.sql(
        f"select {LIST_COLUMNS} from `tabTC Ticket` t {LIST_JOINS} where {where} order by t.modified desc limit %(_limit)s",
        {**params, "_limit": min(cint(limit) or config.get_int("export_max_rows"), config.get_int("export_max_rows"))},
        as_dict=True,
    )


def suggest(search: str, limit=10) -> list[dict]:
    """Autocomplete: scoped identically to the list."""
    ctx = _internal()
    where, params = _where(ctx, None, "all", search, None)
    return frappe.db.sql(
        f"select t.name, t.subject, t.status from `tabTC Ticket` t where {where} order by t.modified desc limit %(_limit)s",
        {**params, "_limit": clamp_page(limit, 10, 20)},
        as_dict=True,
    )


# ----------------------------------------------------------------------------- detail
def get_ticket(name: str, active_org=None) -> dict:
    ctx = _internal()
    if not name or not access.can_view_ticket(ctx, name):
        throw(TCNotFound, "Ticket not found.", ticket=name)
    doc = frappe.get_doc("TC Ticket", name)
    wf = engine.load(doc.workflow)
    row = frappe.db.sql(
        f"select {LIST_COLUMNS} from `tabTC Ticket` t {LIST_JOINS} where t.name = %s", name, as_dict=True
    )[0]
    tv = frappe.get_doc("TC Ticket Type Version", f"{doc.ticket_type}-S{doc.type_version}")
    names = _person_names(
        {doc.requester, doc.accountable_owner}
        | {r.person for r in frappe.db.get_all("TC Ticket Assignment", {"ticket": name}, ["person"]) if r.person}
    )
    kinds = service.actor_kinds(ctx, doc)
    detail = {
        **row,
        "description": doc.description,
        "acceptance_criteria": doc.acceptance_criteria,
        "resolution_note": doc.resolution_note,
        "closure_reason": doc.closure_reason,
        "complexity": doc.complexity,
        "estimated_effort_hours": doc.estimated_effort_hours,
        "source_channel": doc.source_channel,
        "region": doc.region,
        "workflow": doc.workflow,
        "type_version": doc.type_version,
        "state_label": wf.states[doc.status].label if doc.status in wf.states else doc.status,
        "timestamps": {f: doc.get(f) for f in (
            "submitted_at", "assigned_at", "accepted_at", "started_at", "first_response_at",
            "review_submitted_at", "resolved_at", "closed_at")},
        "custom_fields": json.loads(doc.custom_fields_json) if doc.custom_fields_json else {},
        "schema": [
            {"field_key": f.field_key, "field_label": f.field_label, "field_type": f.field_type, "is_required": f.is_required, "choices": f.choices}
            for f in tv.fields
        ],
        "assignments": [
            {**a, "person_name": names.get(a.person)}
            for a in frappe.db.get_all(
                "TC Ticket Assignment", {"ticket": name}, ["name", "assignment_role", "person", "state", "assigned_at", "accepted_at", "ended_at", "reason", "lifecycle_segment"],
                order_by="creation asc",
            )
        ],
        "participants": [
            {**p, "person_name": _person_names({p.person}).get(p.person)}
            for p in frappe.db.get_all("TC Ticket Participant", {"ticket": name, "state": "Active"}, ["name", "person", "participant_role", "reason"])
        ],
        "approvals": [
            {**a, "approver_name": _person_names({a.approver}).get(a.approver)}
            for a in frappe.db.get_all(
                "TC Ticket Approval", {"ticket": name}, ["name", "stage", "approver", "state", "decision_reason", "requested_at", "decided_at", "lifecycle_segment"],
                order_by="creation asc",
            )
        ],
        "relationships": _visible_relationships(ctx, name),
        "comments": _comments(name),
        "events": _events(name),
        "attachments": attachments.listing(name),
        "sla": sla.for_ticket(name),
        "sla_policy": doc.sla_policy,
        "metrics": metrics.ticket_metrics(name),
        "actions": service.available_actions(ctx, doc),
        "viewer": {
            "person": ctx.person,
            "kinds": sorted(kinds),
            "can_manage": "Ticket Manager" in kinds,
            "can_comment": bool(kinds),
            "can_publish": "Ticket Manager" in kinds and bool(tv.allows_client_visibility),
        },
    }
    return detail


def _person_names(ids) -> dict:
    ids = [i for i in ids if i]
    if not ids:
        return {}
    rows = frappe.db.sql("select name, full_name from `tabTC Person` where name in %(ids)s", {"ids": ids}, as_dict=True)
    return {r.name: r.full_name for r in rows}


def _visible_relationships(ctx, name: str) -> list[dict]:
    """Related tickets the viewer cannot see are omitted entirely (no titles, no counts)."""
    rels = frappe.db.sql(
        """select name, ticket, related_ticket, relation_type, is_mandatory, is_waived, waiver_reason
           from `tabTC Ticket Relationship` where ticket = %(n)s or related_ticket = %(n)s""",
        {"n": name},
        as_dict=True,
    )
    others = {r.related_ticket if r.ticket == name else r.ticket for r in rels}
    if not others:
        return []
    visible = {
        r.name: r
        for r in frappe.db.sql(
            f"select t.name, t.subject, t.status, t.state_group from `tabTC Ticket` t where t.name in %(ids)s and {access.ticket_scope_sql(ctx, 't')}",
            {"ids": list(others)},
            as_dict=True,
        )
    }
    out = []
    for r in rels:
        other = r.related_ticket if r.ticket == name else r.ticket
        if other not in visible:
            continue
        out.append({**r, "direction": "outgoing" if r.ticket == name else "incoming", "other": visible[other]})
    return out


def _comments(name: str) -> list[dict]:
    rows = frappe.db.sql(
        """select c.name, c.author, p.full_name as author_name, c.visibility, c.body, c.creation
           from `tabTC Ticket Comment` c left join `tabTC Person` p on p.name = c.author
           where c.ticket = %s order by c.creation asc, c.name asc""",
        name,
        as_dict=True,
    )
    return rows


def _events(name: str) -> list[dict]:
    rows = frappe.db.sql(
        """select e.sequence, e.event_type, e.actor, p.full_name as actor_name, e.occurred_at, e.from_status, e.to_status,
                  e.reason, e.payload_json, e.lifecycle_segment
           from `tabTC Ticket Event` e left join `tabTC Person` p on p.name = e.actor
           where e.ticket = %s order by e.sequence asc""",
        name,
        as_dict=True,
    )
    for r in rows:
        r["payload"] = json.loads(r.pop("payload_json")) if r.get("payload_json") else {}
    return rows


# --------------------------------------------------------------------- composite views
def my_work(active_org=None) -> dict:
    ctx = _internal()
    sections = {}
    for key, scope, extra in (
        ("assigned", "mine", {}),
        ("to_review", "review", {}),
        ("created", "created", {"open_only": 1}),
        ("watching", "watching", {"open_only": 1}),
    ):
        sections[key] = list_tickets(extra, scope, None, "due asc", 1, 50, active_org)["rows"]
    overdue = list_tickets({"overdue": 1}, "mine", None, "due asc", 1, 50, active_org)
    blocked = list_tickets({"state_group": "Blocked"}, "mine", None, "modified desc", 1, 50, active_org)
    sections["overdue"], sections["blocked"] = overdue["rows"], blocked["rows"]
    sections["counts"] = {k: len(v) for k, v in sections.items()}
    return sections


def department_queue(active_org=None, unit_scope=None) -> dict:
    """Unassigned / assigned / triage / workload / escalation view for people with authority."""
    ctx = _internal()
    org = access.active_org_for(ctx, active_org)
    manage = access.manage_scope_sql(ctx, "t")
    if manage == "0":
        throw(TCForbidden, "Queue views need manager authority.")
    where, params = _where(ctx, {"responsible_unit_scope": unit_scope} if unit_scope else None, "all", None, org)
    base = f"{where} and {manage} and t.state_group not in ('Draft','Closed','Cancelled','Rejected','Duplicate','Resolved')"
    cols = LIST_COLUMNS
    unassigned = frappe.db.sql(
        f"select {cols} from `tabTC Ticket` t {LIST_JOINS} where {base} and t.state_group = 'Open' and t.accountable_owner is null order by t.current_due_at is null, t.current_due_at limit 100",
        params, as_dict=True,
    )
    pending = frappe.db.sql(
        f"select {cols} from `tabTC Ticket` t {LIST_JOINS} where {base} and t.state_group = 'Assigned' order by t.modified limit 100",
        params, as_dict=True,
    )
    workload = frappe.db.sql(
        f"select t.accountable_owner as person, ow.full_name as person_name, count(*) as open_tickets, "
        f"sum(t.current_due_at < now()) as overdue from `tabTC Ticket` t left join `tabTC Person` ow on ow.name = t.accountable_owner "
        f"where {base} and t.accountable_owner is not null group by t.accountable_owner, ow.full_name order by open_tickets desc limit 100",
        params, as_dict=True,
    )
    escalations = frappe.db.sql(
        f"select {cols} from `tabTC Ticket` t {LIST_JOINS} where {base} and t.current_due_at < now() order by t.current_due_at limit 100",
        params, as_dict=True,
    )
    return {"unassigned": unassigned, "pending_acceptance": pending, "workload": workload, "overdue": escalations}


def approvals_inbox() -> list[dict]:
    ctx = _internal()
    return frappe.db.sql(
        f"""select ap.name as approval, ap.ticket, ap.stage, ap.requested_at, ap.approver, t.subject, t.priority, t.acceptance_criteria,
                   t.resolution_note, t.version, t.current_due_at, ow.full_name as owner_name, rq.full_name as requester_name
            from `tabTC Ticket Approval` ap join `tabTC Ticket` t on t.name = ap.ticket
            left join `tabTC Person` ow on ow.name = t.accountable_owner left join `tabTC Person` rq on rq.name = t.requester
            where ap.state = 'Pending' and ap.lifecycle_segment = t.lifecycle_segment
              and (ap.approver = %(me)s or ap.approver in (
                    select d.principal from `tabTC Delegated Authority` d where d.delegate = %(me)s and d.operation = 'Approve Tickets'
                      and d.state = 'Active' and (d.valid_from is null or d.valid_from <= curdate()) and (d.valid_to is null or d.valid_to >= curdate())))
              and {access.ticket_scope_sql(ctx, 't')}
            order by ap.requested_at asc limit 100""",
        {"me": ctx.person},
        as_dict=True,
    )


def board(active_org=None, filters=None) -> dict:
    """Kanban: one column per canonical state group, with the same scoping as the list."""
    cols = {}
    for group in ("Open", "Assigned", "In Progress", "Blocked", "On Hold", "Review", "Resolved"):
        f = {**(filters or {}), "state_group": group}
        r = list_tickets(f, "all", None, "priority desc", 1, 50, active_org)
        cols[group] = {"rows": r["rows"], "total": r["total"]}
    return cols
