"""Identity / organisation API: session context, organisation switcher, directory."""
from __future__ import annotations

import frappe

from tesseract_central.api._base import endpoint
from tesseract_central.permissions import access
from tesseract_central.permissions import roles as R
from tesseract_central.utils.common import TCForbidden, cache, clamp_page, throw


def _labels(table, names, label_field):
    if not names:
        return {}
    return {r.name: r[label_field] for r in frappe.db.sql(f"select name, {label_field} from `tab{table}` where name in %(n)s", {"n": list(names)}, as_dict=True)}


@endpoint()
def my_context():
    """Who am I, which organisations may I switch between, and which scoped authority do I hold."""
    ctx = access.get_context()
    roles = set(frappe.get_roles())
    base = {
        "user": ctx.user, "person": ctx.person, "full_name": ctx.person_name, "internal": ctx.internal, "is_client": ctx.is_client,
        "is_org_admin": R.ROLE_ORG_ADMIN in roles, "is_configurator": R.ROLE_CONFIGURATOR in roles, "is_auditor": R.ROLE_AUDITOR in roles,
    }
    if not ctx.has_access:
        return {**base, "organisations": [], "active_organisation": None, "message": "Your account is not yet verified for Tesseract Central. Contact an administrator."}
    switchable = sorted(set(ctx.org_ids) | set(ctx.lead_org_ids))
    labels = _labels("TC Organisation", switchable, "org_name")
    stored = cache().hget("tc_active_org", ctx.user)
    active = stored if stored in switchable else None
    scope_rows = frappe.db.sql(
        """select s.name, u.unit_label, s.organisation from `tabTC Unit Scope` s join `tabTC Organisation Unit` u on u.name = s.unit
           where s.name in %(n)s""",
        {"n": list(ctx.unit_scope_ids | ctx.lead_scope_ids) or [""]},
        as_dict=True,
    )
    return {
        **base,
        "organisations": [{"name": o, "org_name": labels.get(o, o)} for o in switchable],
        "active_organisation": active,
        "unit_scopes": scope_rows,
        "leads": sorted(ctx.lead_scope_ids),
        "grants": [{"role": g.role, "scope_type": g.scope_type, "organisation": g.organisation, "unit_scope": g.unit_scope,
                    "project": g.project, "external_organisation": g.external_organisation} for g in ctx.grants if g.scope_type != "Case"],
        "can_manage_any": access.manage_scope_sql(ctx, "t") != "0",
        "client_organisations": [c.external_organisation for c in ctx.client_scopes],
    }


@endpoint(("POST",))
def switch_organisation(organisation=None):
    """Organisation switcher: only *active authorised* memberships can be selected."""
    ctx = access.get_context()
    if not ctx.internal:
        throw(TCForbidden, "You do not have access to Tesseract Central.")
    org = access.active_org_for(ctx, organisation)
    if org:
        cache().hset("tc_active_org", ctx.user, org)
    else:
        cache().hdel("tc_active_org", ctx.user)
    return {"active_organisation": org}


@endpoint()
def directory(search=None, organisation=None, limit=50):
    """Authorised members only: people who share an active organisation with the caller."""
    ctx = access.get_context()
    if not ctx.internal:
        throw(TCForbidden, "You do not have access to Tesseract Central.")
    orgs = set(ctx.org_ids) | set(ctx.lead_org_ids)
    if organisation:
        orgs &= {organisation}
    if not orgs:
        return []
    eff = "m.state='Active' and (m.valid_from is null or m.valid_from <= curdate()) and (m.valid_to is null or m.valid_to >= curdate())"
    return frappe.db.sql(
        f"""select p.name, p.full_name, group_concat(distinct o.org_name order by o.org_name separator ', ') as organisations
            from `tabTC Person` p join `tabTC Organisation Membership` m on m.person = p.name and {eff}
            join `tabTC Organisation` o on o.name = m.organisation
            where p.status = 'Active' and p.identity_state = 'Verified' and m.organisation in %(orgs)s and p.full_name like %(q)s
            group by p.name, p.full_name order by p.full_name limit %(lim)s""",
        {"orgs": list(orgs), "q": f"%{(search or '').strip()[:60]}%", "lim": clamp_page(limit, 50, 100)},
        as_dict=True,
    )


@endpoint()
def org_tree():
    """Department view (units per organisation) and the independent reporting tree (visible slice)."""
    ctx = access.get_context()
    if not ctx.internal:
        throw(TCForbidden, "You do not have access to Tesseract Central.")
    orgs = frappe.db.get_all("TC Organisation", {"is_active": 1}, ["name", "org_name", "org_type", "parent_organisation"])
    units = frappe.db.sql(
        """select s.name as scope, s.organisation, u.name as unit, u.unit_label, u.unit_type, u.parent_unit, u.status
           from `tabTC Unit Scope` s join `tabTC Organisation Unit` u on u.name = s.unit where s.is_active = 1""",
        as_dict=True,
    )
    return {"organisations": orgs, "units": units}
