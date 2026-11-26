"""Scoped access resolution (RBAC + ABAC + relationship based). Deny by default.

`get_context(user)` resolves a verified, active person and everything they are *currently*
entitled to. Effective dates are evaluated at resolution time. Business-data access is NEVER
inferred from Slack membership, job title, or unresolved/quarantined identities.

The ticket visibility rules live in ONE place: `ticket_scope_sql`. List endpoints, the
`permission_query_conditions` hook, document-level checks, search, export and notifications
all call it, so they cannot drift apart (see tests/test_visibility_matrix.py).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import frappe

from tesseract_central.permissions import roles as R
from tesseract_central.utils.common import cache, today

# Bump the suffix whenever AccessContext changes shape: old pickles are then simply ignored after a deploy.
_CACHE_KEY = "tc_access_ctx:v2"
_EFFECTIVE = (
    "state = 'Active' AND (valid_from IS NULL OR valid_from <= %(today)s) "
    "AND (valid_to IS NULL OR valid_to >= %(today)s)"
)


# -------------------------------------------------------------------- dataclasses
@dataclass(frozen=True)
class Grant:
    role: str
    scope_type: str
    organisation: str | None = None
    unit_scope: str | None = None
    project: str | None = None
    external_organisation: str | None = None
    case_ticket: str | None = None


@dataclass(frozen=True)
class ClientScope:
    external_organisation: str
    client_role: str
    all_projects: bool
    projects: frozenset


@dataclass(frozen=True)
class AccessContext:
    user: str
    person: str | None = None
    person_name: str | None = None
    internal: bool = False
    org_ids: frozenset = frozenset()
    unit_scope_ids: frozenset = frozenset()  # direct unit memberships
    lead_scope_ids: frozenset = frozenset()  # HOD / lead appointments, descendants expanded
    lead_org_ids: frozenset = frozenset()  # org-level appointments, descendants expanded
    subordinate_ids: frozenset = frozenset()
    pm_projects: frozenset = frozenset()
    member_projects: frozenset = frozenset()
    grants: tuple = ()
    delegated_scope_ids: frozenset = frozenset()
    delegated_org_ids: frozenset = frozenset()
    client_scopes: tuple = ()
    case_tickets: frozenset = frozenset()
    roles_held: frozenset = field(default_factory=frozenset)

    @property
    def is_client(self) -> bool:
        return bool(self.client_scopes)

    @property
    def has_access(self) -> bool:
        return self.internal or self.is_client

    def can_act_as_org(self, org: str | None) -> bool:
        return bool(org) and org in self.org_ids


# ------------------------------------------------------------------ tree helpers
def _descendants(parent_map: dict, roots) -> set:
    """parent_map: child -> parent. Returns roots plus all descendants (cycle safe)."""
    children: dict = {}
    for child, parent in parent_map.items():
        if parent:
            children.setdefault(parent, set()).add(child)
    out, stack = set(), list(roots)
    while stack:
        n = stack.pop()
        if n in out:
            continue
        out.add(n)
        stack.extend(children.get(n, ()))
    return out


def _unit_parent_map() -> dict:
    return {r.name: r.parent_unit for r in frappe.db.sql("select name, parent_unit from `tabTC Organisation Unit`", as_dict=True)}


def _org_parent_map() -> dict:
    return {r.name: r.parent_organisation for r in frappe.db.sql("select name, parent_organisation from `tabTC Organisation`", as_dict=True)}


def org_with_descendants(org: str) -> set:
    return _descendants(_org_parent_map(), [org])


def expand_scopes(scope_ids, include_descendants=True) -> set:
    """Unit scope -> itself plus scopes of descendant units in the same organisation."""
    scope_ids = list(scope_ids)
    if not scope_ids:
        return set()
    rows = frappe.db.sql("select name, unit, organisation from `tabTC Unit Scope` where is_active = 1", as_dict=True)
    by_name = {r.name: r for r in rows}
    out = {s for s in scope_ids if s in by_name}
    if not include_descendants:
        return out
    unit_parent = _unit_parent_map()
    for s in list(out):
        base = by_name[s]
        for u in _descendants(unit_parent, [base.unit]):
            for r in rows:
                if r.unit == u and r.organisation == base.organisation:
                    out.add(r.name)
    return out


# ------------------------------------------------------------------- resolution
def _person_for_user(user: str):
    rows = frappe.db.sql(
        """select p.name, p.full_name, p.status, p.identity_state
           from `tabTC Person` p join `tabUser` u on u.name = p.user
           where p.user = %s and u.enabled = 1""",
        user,
        as_dict=True,
    )
    return rows[0] if rows else None


def _build_context(user: str) -> AccessContext:
    if not user or user in ("Guest",):
        return AccessContext(user=user or "Guest")
    p = _person_for_user(user)
    # Deny by default: unresolved / quarantined / unverified identities get nothing.
    if not p or p.status != "Active" or p.identity_state != "Verified":
        return AccessContext(user=user)
    person, params = p.name, {"today": today(), "person": p.name}
    sql = frappe.db.sql

    org_ids = {
        r[0]
        for r in sql(
            f"""select m.organisation from `tabTC Organisation Membership` m
                join `tabTC Organisation` o on o.name = m.organisation and o.is_active = 1
                where m.person = %(person)s and m.{_EFFECTIVE}""",
            params,
        )
    }
    unit_scope_ids = {
        r[0]
        for r in sql(
            f"""select m.unit_scope from `tabTC Unit Membership` m
                join `tabTC Unit Scope` s on s.name = m.unit_scope and s.is_active = 1
                where m.person = %(person)s and m.{_EFFECTIVE}""",
            params,
        )
    }

    lead_scopes, lead_orgs = set(), set()
    for a in sql(
        f"""select target_type, organisation, unit_scope, include_descendants
            from `tabTC Leadership Appointment` where person = %(person)s and {_EFFECTIVE}""",
        params,
        as_dict=True,
    ):
        if a.target_type == "Organisation" and a.organisation:
            lead_orgs |= org_with_descendants(a.organisation) if a.include_descendants else {a.organisation}
        elif a.unit_scope:
            lead_scopes |= expand_scopes([a.unit_scope], bool(a.include_descendants))

    # Reporting chain (Primary + Functional; dotted line grants no work visibility).
    edges: dict = {}
    for r in sql(
        f"""select person, manager from `tabTC Reporting Relationship`
            where relationship_type in ('Primary', 'Functional') and {_EFFECTIVE}""",
        params,
        as_dict=True,
    ):
        edges.setdefault(r.manager, set()).add(r.person)
    subs, stack = set(), list(edges.get(person, ()))
    while stack:
        n = stack.pop()
        if n in subs or n == person:
            continue
        subs.add(n)
        stack.extend(edges.get(n, ()))

    pm, member = set(), set()
    for r in sql(
        f"""select project, project_role from `tabTC Project Membership`
            where person = %(person)s and {_EFFECTIVE}""",
        params,
        as_dict=True,
    ):
        member.add(r.project)
        if r.project_role == "Project Manager":
            pm.add(r.project)

    grants, case_tickets, roles_held = [], set(), set()
    for g in sql(
        f"""select role, scope_type, organisation, unit_scope, project, external_organisation, case_ticket
            from `tabTC Role Grant` where person = %(person)s and {_EFFECTIVE}""",
        params,
        as_dict=True,
    ):
        grants.append(Grant(**g))
        roles_held.add(g.role)
        if g.scope_type == "Case" and g.case_ticket:
            case_tickets.add(g.case_ticket)

    d_scopes, d_orgs = set(), set()
    for d in sql(
        f"""select principal, operation, organisation, unit_scope from `tabTC Delegated Authority`
            where delegate = %(person)s and operation in ('Assign Tickets', 'Triage Queue') and {_EFFECTIVE}""",
        params,
        as_dict=True,
    ):
        if d.unit_scope:
            d_scopes |= expand_scopes([d.unit_scope])
        if d.organisation:
            d_orgs.add(d.organisation)

    client_scopes = []
    for c in sql(
        f"""select name, external_organisation, client_role, all_projects
            from `tabTC Client Membership` where person = %(person)s and {_EFFECTIVE}""",
        params,
        as_dict=True,
    ):
        projs = {r[0] for r in sql("select project from `tabTC Client Membership Project` where parent = %s", c.name)}
        client_scopes.append(ClientScope(c.external_organisation, c.client_role, bool(c.all_projects), frozenset(projs)))

    internal = bool(org_ids or unit_scope_ids or lead_scopes or lead_orgs or grants or pm)
    return AccessContext(
        user=user,
        person=person,
        person_name=p.full_name,
        internal=internal,
        org_ids=frozenset(org_ids),
        unit_scope_ids=frozenset(unit_scope_ids),
        lead_scope_ids=frozenset(lead_scopes),
        lead_org_ids=frozenset(lead_orgs),
        subordinate_ids=frozenset(subs),
        pm_projects=frozenset(pm),
        member_projects=frozenset(member | pm),
        grants=tuple(grants),
        delegated_scope_ids=frozenset(d_scopes),
        delegated_org_ids=frozenset(d_orgs),
        client_scopes=tuple(client_scopes),
        case_tickets=frozenset(case_tickets),
        roles_held=frozenset(roles_held),
    )


def get_context(user: str | None = None) -> AccessContext:
    user = user or frappe.session.user
    c = cache()
    try:
        hit = c.hget(_CACHE_KEY, user)
    except Exception:  # an unreadable entry (e.g. written by older code) is treated as a miss
        hit = None
    if isinstance(hit, AccessContext):
        return hit
    ctx = _build_context(user)
    c.hset(_CACHE_KEY, user, ctx)
    return ctx


def invalidate(user: str | None = None):
    """Drop cached authorisation. Called on every membership / grant / identity change."""
    c = cache()

    def _do():
        if user:
            c.hdel(_CACHE_KEY, user)
        else:
            c.delete_key(_CACHE_KEY)

    _do()
    # also after commit: a concurrent request must not re-cache pre-commit state
    frappe.db.after_commit.add(_do)


def expire_effective_dates():
    """Daily hygiene: end rows whose valid_to has passed and drop cached contexts."""
    t = today()
    for dt_name in (
        "TC Organisation Membership", "TC Unit Membership", "TC Reporting Relationship",
        "TC Leadership Appointment", "TC Project Membership", "TC Client Membership",
    ):
        end_state = "Revoked" if dt_name == "TC Client Membership" else "Ended"
        frappe.db.sql(
            f"update `tab{dt_name}` set state = %s where state in ('Active', 'Invited') and valid_to is not null and valid_to < %s",
            (end_state, t),
        )
    frappe.db.sql(
        "update `tabTC Role Grant` set state = 'Revoked' where state = 'Active' and valid_to is not null and valid_to < %s", t
    )
    cache().delete_key(_CACHE_KEY)


# ------------------------------------------------------------- SQL predicates
def _esc(v) -> str:
    return frappe.db.escape(v)


def _in(col: str, values) -> str:
    values = sorted(v for v in values if v)
    return "0" if not values else f"{col} IN ({', '.join(_esc(v) for v in values)})"


def _grant_clause(ctx: AccessContext, a: str, role_names) -> list[str]:
    """Non-case grants -> SQL clauses over ticket alias `a` (restricted tickets excluded by caller)."""
    clauses = []
    for g in ctx.grants:
        if g.role not in role_names or g.scope_type == "Case":
            continue
        if g.scope_type == "Global":
            clauses.append("1")
        elif g.scope_type == "Organisation" and g.organisation:
            clauses.append(_in(f"{a}.responsible_org", org_with_descendants(g.organisation)))
        elif g.scope_type == "Unit Scope" and g.unit_scope:
            clauses.append(_in(f"{a}.responsible_unit_scope", expand_scopes([g.unit_scope])))
        elif g.scope_type == "Project" and g.project:
            clauses.append(f"{a}.project = {_esc(g.project)}")
        elif g.scope_type == "External Organisation" and g.external_organisation:
            clauses.append(f"{a}.external_organisation = {_esc(g.external_organisation)}")
    return clauses


def manage_scope_sql(ctx: AccessContext, a: str = "t") -> str:
    """Tickets the person may triage/assign/administer (authority, not mere visibility)."""
    if not ctx.internal:
        return "0"
    parts = _grant_clause(ctx, a, R.MANAGE_ROLES)
    parts += [
        _in(f"{a}.responsible_unit_scope", ctx.lead_scope_ids),
        _in(f"{a}.responsible_org", ctx.lead_org_ids),
        _in(f"{a}.project", ctx.pm_projects),
        _in(f"{a}.responsible_unit_scope", ctx.delegated_scope_ids),
        _in(f"{a}.responsible_org", ctx.delegated_org_ids),
    ]
    return "(" + " OR ".join(p for p in parts if p != "0") + ")" if any(p != "0" for p in parts) else "0"


def _participation_sql(ctx: AccessContext, a: str) -> str:
    me = _esc(ctx.person)
    return (
        f"({a}.requester = {me} OR {a}.accountable_owner = {me}"
        f" OR EXISTS (SELECT 1 FROM `tabTC Ticket Assignment` ta WHERE ta.ticket = {a}.name AND ta.person = {me}"
        f" AND ta.state IN ('Pending Acceptance', 'Accepted'))"
        f" OR EXISTS (SELECT 1 FROM `tabTC Ticket Participant` tp WHERE tp.ticket = {a}.name AND tp.person = {me}"
        f" AND tp.state = 'Active' AND tp.participant_role IN ('Requester', 'Contributor', 'Reviewer', 'Approver')))"
    )


def ticket_scope_sql(ctx: AccessContext, a: str = "t", active_org: str | None = None) -> str:
    """The single definition of 'which tickets may this internal person see'."""
    if not ctx.internal:
        return "0"
    me = _esc(ctx.person)
    excluded = (
        f"NOT EXISTS (SELECT 1 FROM `tabTC Ticket Participant` ex WHERE ex.ticket = {a}.name AND ex.person = {me}"
        f" AND ex.state = 'Active' AND ex.participant_role = 'Excluded (Conflict)')"
    )
    case = _in(f"{a}.name", ctx.case_tickets)

    broad = _grant_clause(ctx, a, R.VIEW_ROLES)
    broad += [
        _in(f"{a}.responsible_unit_scope", ctx.lead_scope_ids),
        _in(f"{a}.responsible_org", ctx.lead_org_ids),
        _in(f"{a}.project", ctx.pm_projects),
        _in(f"{a}.responsible_unit_scope", ctx.delegated_scope_ids),
        _in(f"{a}.responsible_org", ctx.delegated_org_ids),
    ]
    broad_sql = " OR ".join(p for p in broad if p != "0") or "0"

    if ctx.subordinate_ids:
        subs = sorted(ctx.subordinate_ids)
        in_subs = ", ".join(_esc(s) for s in subs)
        sub_sql = (
            f"({a}.visibility IN ('Project', 'Unit', 'Organisation') AND ({a}.accountable_owner IN ({in_subs}) OR {a}.requester IN ({in_subs})"
            # non-correlated so the optimiser can materialise it once (benchmarked: 600 ms -> see ADR-007)
            f" OR {a}.name IN (SELECT sa.ticket FROM `tabTC Ticket Assignment` sa WHERE sa.person IN ({in_subs})"
            f" AND sa.assignment_role = 'Assignee' AND sa.state IN ('Pending Acceptance', 'Accepted'))))"
        )
    else:
        sub_sql = "0"

    unit_member = f"({a}.visibility IN ('Unit', 'Organisation') AND {_in(f'{a}.responsible_unit_scope', ctx.unit_scope_ids)})"
    org_member = f"({a}.visibility = 'Organisation' AND {_in(f'{a}.responsible_org', ctx.org_ids)})"
    project_member = f"({a}.visibility IN ('Project', 'Unit', 'Organisation') AND {_in(f'{a}.project', ctx.member_projects)})"

    non_restricted = (
        f"({a}.visibility != 'Restricted' AND ({broad_sql} OR {sub_sql} OR {unit_member} OR {org_member} OR {project_member}))"
    )
    # drafts are visible to their requester only
    draft_rule = f"({a}.state_group != 'Draft' OR {a}.requester = {me})"
    sql = f"({excluded} AND {draft_rule} AND ({_participation_sql(ctx, a)} OR {case} OR {non_restricted}))"
    if active_org:
        o = _esc(active_org)
        sql = f"({sql} AND ({a}.responsible_org = {o} OR {a}.requesting_org = {o}))"
    return sql


def client_scope_sql(ctx: AccessContext, a: str = "t") -> str:
    """Client portal visibility: published tickets inside the member's explicit client/project scope."""
    if not ctx.is_client or not ctx.person:
        return "0"
    parts = []
    for cs in ctx.client_scopes:
        proj = "1" if cs.all_projects else _in(f"{a}.project", cs.projects)
        if proj == "0":
            continue
        parts.append(f"({a}.external_organisation = {_esc(cs.external_organisation)} AND {proj})")
    scope = " OR ".join(parts) or "0"
    me = _esc(ctx.person)
    return (
        f"(({a}.client_visible = 1 AND {a}.state_group != 'Draft' AND ({scope})) OR ({a}.requester = {me}))"
    )


# ----------------------------------------------------------- document level API
def _exists(sql_predicate: str, ticket: str) -> bool:
    return bool(
        frappe.db.sql(f"select 1 from `tabTC Ticket` t where t.name = %s and {sql_predicate} limit 1", ticket)
    )


def can_view_ticket(ctx: AccessContext, ticket: str, active_org: str | None = None) -> bool:
    return ctx.internal and _exists(ticket_scope_sql(ctx, "t", active_org), ticket)


def can_view_ticket_as_client(ctx: AccessContext, ticket: str) -> bool:
    return ctx.is_client and _exists(client_scope_sql(ctx, "t"), ticket)


def can_manage_ticket(ctx: AccessContext, ticket: str) -> bool:
    """Authority to triage/assign/administer. Always requires visibility too."""
    return can_view_ticket(ctx, ticket) and _exists(manage_scope_sql(ctx, "t"), ticket)


def is_excluded(ctx: AccessContext, ticket: str) -> bool:
    return bool(
        frappe.db.sql(
            "select 1 from `tabTC Ticket Participant` where ticket=%s and person=%s and state='Active' "
            "and participant_role='Excluded (Conflict)' limit 1",
            (ticket, ctx.person),
        )
    )


def active_org_for(ctx: AccessContext, requested: str | None) -> str | None:
    """Validate an organisation-switcher selection against active authorised memberships."""
    from tesseract_central.utils.common import TCForbidden, throw

    if not requested or requested == "ALL":
        return None
    allowed = set(ctx.org_ids) | set(ctx.lead_org_ids)
    if requested not in allowed:
        throw(TCForbidden, "You are not an active member of that organisation.", organisation=requested)
    return requested
