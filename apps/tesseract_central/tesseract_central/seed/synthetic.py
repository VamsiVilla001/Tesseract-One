"""Synthetic world builder (development + automated tests ONLY).

Nothing here runs on install. It creates fictional organisations' structure, people, users,
memberships, appointments, clients and projects through the normal DocType controllers so
every validation still applies. Real employees are never created from this module.
"""
from __future__ import annotations

import json
import os
from types import SimpleNamespace

import frappe

from tesseract_central.permissions import access
from tesseract_central.permissions import roles as R

_DIR = os.path.join(os.path.dirname(__file__), "synthetic")
DOMAIN = "tc-synth.example"  # reserved TLD: never routable


def structure() -> dict:
    with open(os.path.join(_DIR, "structure.json"), encoding="utf-8") as fh:
        return json.load(fh)


def _insert(doc: dict):
    d = frappe.get_doc(doc)
    d.flags.ignore_permissions = True
    d.insert()
    return d


def build_structure() -> SimpleNamespace:
    s = structure()
    w = SimpleNamespace(orgs={}, regions={}, units={}, scopes={})
    for o in s["organisations"]:
        w.orgs[o["org_code"]] = _insert(
            {"doctype": "TC Organisation", "org_code": o["org_code"], "org_name": o["org_name"], "org_type": o["org_type"],
             "parent_organisation": o.get("parent"), "is_active": 1}
        ).name
    for r in s["regions"]:
        w.regions[r["region_code"]] = _insert({"doctype": "TC Region", **r}).name
    for dept in s["departments"]:
        w.units[dept] = _insert(
            {"doctype": "TC Organisation Unit", "unit_label": dept, "unit_type": "Department", "status": "Draft", "source_reference": "synthetic"}
        ).name
    for dept, teams in s["teams"].items():
        for team in teams:
            w.units[f"{dept}/{team}"] = _insert(
                {"doctype": "TC Organisation Unit", "unit_label": team, "unit_type": "Team", "parent_unit": w.units[dept], "status": "Draft", "source_reference": "synthetic"}
            ).name
    default_org = s["default_scope_organisation"]
    for dept in s["departments"]:
        for org in s["shared_departments"].get(dept, [default_org]):
            w.scopes[(dept, org)] = _insert(
                {"doctype": "TC Unit Scope", "unit": w.units[dept], "organisation": w.orgs[org], "region": w.regions["IN"]}
            ).name
    return w


def make_user(key: str, first: str, *, client=False) -> str:
    email = f"{key}@{DOMAIN}"
    if frappe.db.exists("User", email):
        return email
    u = frappe.get_doc(
        {
            "doctype": "User", "email": email, "first_name": first, "enabled": 1, "send_welcome_email": 0,
            "user_type": "Website User" if client else "System User",
            "new_password": frappe.generate_hash(length=24),
        }
    )
    u.flags.ignore_permissions = True
    u.flags.no_welcome_mail = True
    u.insert()
    return email


def make_person(w, key, full_name, *, orgs=(), status="Active", verified=True, client=False, region="IN", slack=None, primary=None) -> str:
    """Create a person (+ user when verified) and ACTIVE org memberships with synthetic evidence."""
    user = make_user(key, full_name, client=client) if verified or status == "Active" else None
    p = _insert(
        {
            "doctype": "TC Person", "full_name": full_name, "status": status,
            "identity_state": "Verified" if verified else "Unverified", "user": user if verified else None,
            "region": w.regions.get(region), "slack_handle": slack, "work_email": user,
        }
    )
    for org in orgs:
        _insert(
            {
                "doctype": "TC Organisation Membership", "person": p.name, "organisation": w.orgs[org],
                "membership_type": "Primary" if org == (primary or orgs[0]) else "Secondary", "state": "Active",
                "evidence": "synthetic fixture",
            }
        )
    w.people[key] = p.name
    w.users[key] = user
    return p.name


def unit_member(w, key, dept, org, role="Member"):
    _insert(
        {"doctype": "TC Unit Membership", "person": w.people[key], "unit_scope": w.scopes[(dept, org)], "membership_role": role, "state": "Active", "evidence": "synthetic"}
    )


def lead(w, key, dept, org, role="Head of Department", descendants=True):
    _insert(
        {"doctype": "TC Leadership Appointment", "person": w.people[key], "appointment_role": role, "target_type": "Unit Scope",
         "unit_scope": w.scopes[(dept, org)], "include_descendants": 1 if descendants else 0, "state": "Active"}
    )


def reports_to(w, person_key, manager_key, org=None):
    _insert(
        {"doctype": "TC Reporting Relationship", "person": w.people[person_key], "manager": w.people[manager_key],
         "relationship_type": "Primary", "state": "Active", "organisation": w.orgs[org] if org else None, "evidence": "synthetic"}
    )


def grant(w, key, role, scope_type, **scope):
    """`scope` values are already-resolved document names (organisation=..., unit_scope=..., ...)."""
    return _insert(
        {"doctype": "TC Role Grant", "person": w.people[key], "role": role, "scope_type": scope_type, "state": "Active",
         "reason": "synthetic fixture", **scope}
    )


def build_world(include_people=True) -> SimpleNamespace:
    """Fictional organisation exercising every access path used by the test matrix."""
    w = build_structure()
    w.people, w.users, w.clients, w.projects = {}, {}, {}, {}
    if not include_people:
        return w
    S = "TESSERACT"
    # leadership / management
    make_person(w, "ceo", "Synthetic CEO", orgs=[S])
    _insert({"doctype": "TC Leadership Appointment", "person": w.people["ceo"], "appointment_role": "Executive (operational)",
             "target_type": "Organisation", "organisation": w.orgs["TESSERACT-GROUP"], "include_descendants": 1, "state": "Active"})
    make_person(w, "hod_eng_t", "Synthetic HOD Engineering (Tesseract)", orgs=[S])
    make_person(w, "hod_eng_s", "Synthetic HOD Engineering (SKWAD)", orgs=["SKWAD"])
    lead(w, "hod_eng_t", "Engineering", S)
    lead(w, "hod_eng_s", "Engineering", "SKWAD")
    make_person(w, "mgr", "Synthetic Reporting Manager", orgs=[S])
    # staff
    for key, name in (("eng_a", "Synthetic Engineer A"), ("eng_b", "Synthetic Engineer B")):
        make_person(w, key, name, orgs=[S])
        unit_member(w, key, "Engineering", S)
    make_person(w, "eng_s", "Synthetic Engineer SKWAD", orgs=["SKWAD"])
    unit_member(w, "eng_s", "Engineering", "SKWAD")
    make_person(w, "shared", "Synthetic Shared Member", orgs=[S, "SKWAD", "IXG"], primary=S)
    unit_member(w, "shared", "Engineering", S)
    make_person(w, "content_a", "Synthetic Designer", orgs=[S])
    unit_member(w, "content_a", "Content", S)
    make_person(w, "ixg_a", "Synthetic IXG Member", orgs=["IXG"])
    make_person(w, "reviewer", "Synthetic Reviewer", orgs=[S])
    make_person(w, "pm", "Synthetic Project Manager", orgs=[S])
    make_person(w, "outsider", "Synthetic Unrelated Employee", orgs=["IXG"])
    reports_to(w, "eng_a", "mgr", S)
    reports_to(w, "eng_b", "mgr", S)
    # identities that must have NO business access
    make_person(w, "slack_only", "Synthetic Slack Only", status="Pending Verification", verified=False, slack="slack.only")
    make_person(w, "quarantined", "Synthetic Quarantined", status="Quarantined", verified=False)
    # administration
    make_person(w, "auditor", "Synthetic Auditor", orgs=[S])
    grant(w, "auditor", R.ROLE_AUDITOR, "Organisation", organisation=w.orgs[S])
    make_person(w, "tmgr", "Synthetic Triage Manager", orgs=[S])
    grant(w, "tmgr", R.ROLE_TICKET_MANAGER, "Unit Scope", unit_scope=w.scopes[("Engineering", S)])
    make_person(w, "casehandler", "Synthetic Case Handler", orgs=[S])
    make_person(w, "orgadmin", "Synthetic Org Admin", orgs=[S])
    frappe.get_doc("User", w.users["orgadmin"]).add_roles(R.ROLE_ORG_ADMIN)
    make_person(w, "configurator", "Synthetic Configurator", orgs=[S])
    frappe.get_doc("User", w.users["configurator"]).add_roles(R.ROLE_CONFIGURATOR)
    # external clients
    for code, name in (("CLIENT-A", "Synthetic Client A"), ("CLIENT-B", "Synthetic Client B")):
        w.clients[code] = _insert({"doctype": "TC External Organisation", "ext_code": code, "ext_name": name, "ext_kind": "Client", "status": "Active"}).name
    for code, ext in (("PRJ-A1", "CLIENT-A"), ("PRJ-A2", "CLIENT-A"), ("PRJ-B1", "CLIENT-B")):
        w.projects[code] = _insert(
            {"doctype": "TC Project", "project_code": code, "project_name": f"Synthetic {code}", "responsible_organisation": w.orgs[S],
             "external_organisation": w.clients[ext], "status": "Active"}
        ).name
    _insert({"doctype": "TC Project Membership", "project": w.projects["PRJ-A1"], "person": w.people["pm"], "project_role": "Project Manager", "state": "Active"})
    _insert({"doctype": "TC Project Membership", "project": w.projects["PRJ-A1"], "person": w.people["content_a"], "project_role": "Member", "state": "Active"})
    for key, name, ext, role, projects, all_p in (
        ("client_a_admin", "Synthetic Client A Admin", "CLIENT-A", "Client Admin", [], True),
        ("client_a_user", "Synthetic Client A User", "CLIENT-A", "Client Member", ["PRJ-A1"], False),
        ("client_b_user", "Synthetic Client B User", "CLIENT-B", "Client Member", ["PRJ-B1"], False),
    ):
        make_person(w, key, name, orgs=[], client=True)
        _insert(
            {"doctype": "TC Client Membership", "person": w.people[key], "external_organisation": w.clients[ext], "client_role": role,
             "state": "Active", "all_projects": 1 if all_p else 0, "projects": [{"project": w.projects[p]} for p in projects]}
        )
    access.invalidate()
    return w


def set_dev_password(password: str | None = None):
    """Set one shared password on the already-seeded synthetic users (dev sites only; seed_dev is not re-runnable).
    `bench --site tc.localhost execute tesseract_central.seed.synthetic.set_dev_password`"""
    if frappe.conf.get("tc_environment") == "production":
        frappe.throw("Refusing to touch passwords on a production site.")
    from frappe.utils.password import update_password

    pw = password or frappe.generate_hash(length=16)
    users = frappe.get_all("User", {"email": ["like", "%@tc-synth.example"]}, pluck="name")
    for u in users:
        update_password(u, pw)
    frappe.db.commit()
    print(f"Password set on {len(users)} synthetic users: {pw}")
    print("Users:", ", ".join(sorted(users)))


def seed_dev(password: str | None = None):
    """`bench --site <site> execute tesseract_central.seed.synthetic.seed_dev` - dev sites only."""
    if frappe.conf.get("tc_environment") == "production":
        frappe.throw("Refusing to seed synthetic data into a production site.")
    w = build_world()
    password = password or os.environ.get("TC_SEED_PASSWORD")
    from frappe.utils.password import update_password

    pw = password or frappe.generate_hash(length=16)
    for key, email in w.users.items():
        if email:
            update_password(email, pw)
    frappe.db.commit()
    print(f"Seeded synthetic world: {len(w.people)} people. Shared dev password: {pw}")
    print("Users:", ", ".join(sorted(f for f in w.users.values() if f)))
    return {"password_set": True}
