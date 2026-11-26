"""Phase 0: organisation model, identity verification, memberships, reporting, grants, audit."""
import frappe

from tesseract_central.permissions import access
from tesseract_central.permissions import roles as R
from tesseract_central.seed.synthetic import _insert, make_person
from tesseract_central.tests.base import TCTestCase
from tesseract_central.utils.common import TCValidationError


class TestOrgIdentity(TCTestCase):
    # ----------------------------------------------------------- organisation tree
    def test_group_cannot_have_parent_and_no_org_cycles(self):
        with self.assertRaises(TCValidationError):
            _insert({"doctype": "TC Organisation", "org_code": "BAD-GROUP", "org_name": "x", "org_type": "Group", "parent_organisation": self.S})
        tess = frappe.get_doc("TC Organisation", self.S)
        tess.parent_organisation = self.S
        with self.assertRaises(TCValidationError):
            tess.save()
        group = frappe.get_doc("TC Organisation", self.w.orgs["TESSERACT-GROUP"])
        group.org_type = "Business Unit"
        group.parent_organisation = self.w.orgs["SKWAD"]  # SKWAD's parent is the group -> loop
        with self.assertRaises(TCValidationError):
            group.save()

    def test_group_root_is_not_an_operating_unit(self):
        group = frappe.get_doc("TC Organisation", self.w.orgs["TESSERACT-GROUP"])
        self.assertEqual((group.org_type, group.parent_organisation), ("Group", None))
        kids = frappe.db.get_all("TC Organisation", {"parent_organisation": group.name}, pluck="org_code")
        self.assertTrue({"IXG", "SKWAD", "TESSERACT"} <= set(kids))  # operating units; more can be configured

    def test_additional_units_are_configurable_not_hardcoded(self):
        o = _insert({"doctype": "TC Organisation", "org_code": "NEWCO", "org_name": "New Unit", "org_type": "Business Unit", "parent_organisation": self.w.orgs["TESSERACT-GROUP"]})
        self.assertTrue(frappe.db.exists("TC Organisation", o.name))

    def test_region_timezone_must_be_iana(self):
        with self.assertRaises(TCValidationError):
            _insert({"doctype": "TC Region", "region_code": "XX", "region_name": "Nowhere", "timezone": "Mars/Olympus"})

    def test_unit_tree_rejects_loops_and_preserves_labels(self):
        eng = frappe.get_doc("TC Organisation Unit", self.w.units["Engineering"])
        eng.parent_unit = self.w.units["Engineering/Software"]
        with self.assertRaises(TCValidationError):
            eng.save()
        labels = set(frappe.db.get_all("TC Organisation Unit", {"unit_type": "Department"}, pluck="unit_label"))
        for expected in ("Finance and Operation", "C-Level", "LOPS", "BD", "QA", "Broadcast Engineering"):
            self.assertIn(expected, labels)  # exact labels, not normalised
        self.assertEqual(len(labels), 15)
        self.assertTrue(all(s == "Draft" for s in frappe.db.get_all("TC Organisation Unit", pluck="status")))  # suggestions stay Draft

    def test_shared_department_has_one_scope_per_organisation(self):
        scopes = frappe.db.get_all("TC Unit Scope", {"unit": self.w.units["Engineering"]}, pluck="organisation")
        self.assertEqual(len(scopes), 3)
        with self.assertRaises(Exception):  # duplicate (unit, org, region) is rejected by the unique key
            _insert({"doctype": "TC Unit Scope", "unit": self.w.units["Engineering"], "organisation": self.S, "region": self.w.regions["IN"]})

    # ------------------------------------------------------------------- identity
    def test_active_person_must_be_verified_with_a_user(self):
        with self.assertRaises(TCValidationError):
            _insert({"doctype": "TC Person", "full_name": "No User", "status": "Active", "identity_state": "Verified"})
        with self.assertRaises(TCValidationError):
            _insert({"doctype": "TC Person", "full_name": "Unverified", "status": "Active", "identity_state": "Unverified", "user": self.w.users["eng_a"]})

    def test_one_user_account_per_identity(self):
        with self.assertRaises(Exception):
            _insert({"doctype": "TC Person", "full_name": "Dup", "status": "Pending Verification", "user": self.w.users["eng_a"]})

    def test_same_display_name_is_not_merged(self):
        a = _insert({"doctype": "TC Person", "full_name": "Duplicate Name"})
        b = _insert({"doctype": "TC Person", "full_name": "Duplicate Name"})
        self.assertNotEqual(a.name, b.name)  # names alone never merge identities

    def test_slack_membership_never_grants_access(self):
        ctx = access.get_context(self.w.users["slack_only"])
        self.assertFalse(ctx.has_access)
        self.assertEqual(ctx.org_ids, frozenset())

    def test_deactivating_a_person_removes_access_and_sessions(self):
        make_person(self.w, "leaver", "Synthetic Leaver", orgs=["TESSERACT"])
        user = self.w.users["leaver"]
        self.assertTrue(access.get_context(user).internal)
        p = frappe.get_doc("TC Person", self.w.people["leaver"])
        p.status = "Inactive"
        p.save()
        self.assertFalse(access.get_context(user).has_access)
        self.assertNotIn(R.ROLE_USER, frappe.get_roles(user))

    # ----------------------------------------------------------------- memberships
    def test_membership_requires_evidence_to_activate_and_stamps_confirmer(self):
        p = _insert({"doctype": "TC Person", "full_name": "Candidate"})
        with self.assertRaises(TCValidationError):
            _insert({"doctype": "TC Organisation Membership", "person": p.name, "organisation": self.S, "state": "Active"})
        m = _insert({"doctype": "TC Organisation Membership", "person": p.name, "organisation": self.S, "state": "Proposed"})
        m.state, m.evidence = "Active", "HR confirmation letter ref 17"
        m.save()
        self.assertEqual(m.confirmed_by, frappe.session.user)

    def test_proposed_membership_grants_nothing(self):
        make_person(self.w, "proposed_only", "Synthetic Proposed", orgs=[])
        _insert({"doctype": "TC Organisation Membership", "person": self.w.people["proposed_only"], "organisation": self.S, "state": "Proposed"})
        access.invalidate()
        self.assertFalse(access.get_context(self.w.users["proposed_only"]).internal)

    def test_overlapping_membership_and_second_primary_rejected(self):
        shared = self.w.people["shared"]
        with self.assertRaises(TCValidationError):
            _insert({"doctype": "TC Organisation Membership", "person": shared, "organisation": self.w.orgs["SKWAD"], "state": "Active", "evidence": "dup"})
        with self.assertRaises(TCValidationError):
            _insert({"doctype": "TC Organisation Membership", "person": shared, "organisation": self.w.orgs["TESSERACT-GROUP"], "state": "Active",
                     "membership_type": "Primary", "evidence": "second primary"})

    def test_shared_employee_is_one_identity_with_three_scopes(self):
        self.assertEqual(frappe.db.count("TC Person", {"user": self.w.users["shared"]}), 1)
        self.assertEqual(len(access.get_context(self.w.users["shared"]).org_ids), 3)

    def test_unit_membership_allocation_bounds_and_overlap(self):
        with self.assertRaises(TCValidationError):
            _insert({"doctype": "TC Unit Membership", "person": self.w.people["eng_a"], "unit_scope": self.w.scopes[("Content", "TESSERACT")],
                     "allocation_percent": 140, "state": "Active", "evidence": "x"})
        with self.assertRaises(TCValidationError):
            _insert({"doctype": "TC Unit Membership", "person": self.w.people["eng_a"], "unit_scope": self.eng_scope, "state": "Active", "evidence": "dup"})

    # ------------------------------------------------------------------- reporting
    def test_reporting_rejects_self_and_loops_and_duplicate_primary(self):
        mgr, a = self.w.people["mgr"], self.w.people["eng_a"]
        with self.assertRaises(TCValidationError):
            _insert({"doctype": "TC Reporting Relationship", "person": a, "manager": a, "state": "Active"})
        with self.assertRaises(TCValidationError):  # mgr -> eng_a while eng_a -> mgr
            _insert({"doctype": "TC Reporting Relationship", "person": mgr, "manager": a, "state": "Active"})
        with self.assertRaises(TCValidationError):  # second primary manager in the same scope
            _insert({"doctype": "TC Reporting Relationship", "person": a, "manager": self.w.people["ceo"], "state": "Active", "organisation": self.S})

    def test_functional_and_dotted_lines_coexist_with_primary(self):
        _insert({"doctype": "TC Reporting Relationship", "person": self.w.people["eng_a"], "manager": self.w.people["hod_eng_t"],
                 "relationship_type": "Functional", "state": "Active", "organisation": self.S})
        _insert({"doctype": "TC Reporting Relationship", "person": self.w.people["eng_a"], "manager": self.w.people["ceo"],
                 "relationship_type": "Dotted Line", "state": "Active"})
        self.assertIn(self.w.people["eng_a"], access.get_context(self.w.users["hod_eng_t"]).subordinate_ids)
        self.assertNotIn(self.w.people["eng_a"], access.get_context(self.w.users["ceo"]).subordinate_ids)  # dotted line grants no work visibility

    def test_transitive_reporting_chain(self):
        make_person(self.w, "chain_top", "Chain Top", orgs=["TESSERACT"])
        make_person(self.w, "chain_mid", "Chain Mid", orgs=["TESSERACT"])
        make_person(self.w, "chain_low", "Chain Low", orgs=["TESSERACT"])
        for p, m in (("chain_mid", "chain_top"), ("chain_low", "chain_mid")):
            _insert({"doctype": "TC Reporting Relationship", "person": self.w.people[p], "manager": self.w.people[m], "state": "Active", "organisation": self.S})
        subs = access.get_context(self.w.users["chain_top"]).subordinate_ids
        self.assertEqual(subs, frozenset({self.w.people["chain_mid"], self.w.people["chain_low"]}))

    # --------------------------------------------------------------------- grants
    def test_role_grant_validation(self):
        p = self.w.people["eng_b"]
        with self.assertRaises(TCValidationError):  # System Manager can never be granted through TC
            _insert({"doctype": "TC Role Grant", "person": p, "role": "System Manager", "scope_type": "Global", "reason": "x"})
        with self.assertRaises(TCValidationError):  # org-scoped grant without an org
            _insert({"doctype": "TC Role Grant", "person": p, "role": R.ROLE_SCOPED_VIEWER, "scope_type": "Organisation", "reason": "x"})
        with self.assertRaises(TCValidationError):  # case handler must be case-scoped
            _insert({"doctype": "TC Role Grant", "person": p, "role": R.ROLE_CASE_HANDLER, "scope_type": "Global", "reason": "x"})
        with self.assertRaises(frappe.ValidationError):  # case must exist (now a real Link, enforced by the framework)
            _insert({"doctype": "TC Role Grant", "person": p, "role": R.ROLE_CASE_HANDLER, "scope_type": "Case", "case_ticket": "TC-0000000", "reason": "x"})

    def test_grants_expire_by_date(self):
        make_person(self.w, "temp_viewer", "Synthetic Temp Viewer", orgs=["IXG"])
        g = _insert({"doctype": "TC Role Grant", "person": self.w.people["temp_viewer"], "role": R.ROLE_SCOPED_VIEWER, "scope_type": "Organisation",
                     "organisation": self.S, "reason": "audit window", "valid_to": frappe.utils.add_days(frappe.utils.nowdate(), -1)})
        access.invalidate()
        self.assertEqual(len(access.get_context(self.w.users["temp_viewer"]).grants), 0)
        g.valid_to = frappe.utils.add_days(frappe.utils.nowdate(), 5)
        g.save()
        self.assertEqual(len(access.get_context(self.w.users["temp_viewer"]).grants), 1)

    def test_grant_syncs_frappe_role_and_revocation_removes_it(self):
        make_person(self.w, "grantee", "Synthetic Grantee", orgs=["TESSERACT"])
        user = self.w.users["grantee"]
        g = _insert({"doctype": "TC Role Grant", "person": self.w.people["grantee"], "role": R.ROLE_AUDITOR, "scope_type": "Organisation", "organisation": self.S, "reason": "q"})
        self.assertIn(R.ROLE_AUDITOR, frappe.get_roles(user))
        g.state = "Revoked"
        g.save()
        self.assertNotIn(R.ROLE_AUDITOR, frappe.get_roles(user))
        self.assertIn(R.ROLE_USER, frappe.get_roles(user))

    def test_leadership_is_a_scoped_appointment_not_a_global_flag(self):
        with self.assertRaises(TCValidationError):
            _insert({"doctype": "TC Leadership Appointment", "person": self.w.people["eng_a"], "appointment_role": "HOD", "target_type": "Unit Scope"})
        ctx = access.get_context(self.w.users["hod_eng_t"])
        self.assertNotIn(self.eng_scope_skwad, ctx.lead_scope_ids)
        self.assertEqual(ctx.lead_org_ids, frozenset())

    def test_ceo_org_level_appointment_expands_to_descendants(self):
        ctx = access.get_context(self.w.users["ceo"])
        self.assertTrue({self.w.orgs["SKWAD"], self.w.orgs["IXG"], self.S} <= ctx.lead_org_ids)

    # ------------------------------------------------------------- audit / admin
    def test_changes_to_access_data_are_audited_with_before_after(self):
        m = frappe.get_doc("TC Unit Membership", {"person": self.w.people["eng_b"]})
        m.membership_role = "Lead (acting)"
        m.save()
        ev = frappe.get_all("TC Audit Event", {"ref_doctype": "TC Unit Membership", "ref_name": m.name, "action": "TC Unit Membership.update"}, ["before_json", "after_json"])
        self.assertTrue(ev)
        self.assertIn("Lead (acting)", ev[0].after_json)
        self.assertIn("Member", ev[0].before_json)

    def test_audit_events_cannot_be_edited_or_deleted(self):
        name = frappe.db.get_value("TC Audit Event", {}, "name")
        ev = frappe.get_doc("TC Audit Event", name)
        ev.reason = "tamper"
        with self.assertRaises(frappe.PermissionError):
            ev.save()
        with self.assertRaises(frappe.PermissionError):
            ev.delete()

    def test_org_data_is_not_readable_by_ordinary_users_through_generic_apis(self):
        self.as_user("eng_a")
        for dt in ("TC Role Grant", "TC Organisation Membership", "TC Reporting Relationship", "TC Person", "TC Import Row", "TC Client Membership"):
            self.assertFalse(frappe.has_permission(dt, "read", user=self.w.users["eng_a"]), dt)
        self.assertFalse(frappe.has_permission("TC Organisation", "write", user=self.w.users["eng_a"]))

    def test_system_manager_has_no_routine_business_data_access(self):
        frappe.set_user("Administrator")
        make_person(self.w, "sysadmin", "Synthetic SysAdmin", orgs=[])
        frappe.get_doc("User", self.w.users["sysadmin"]).add_roles("System Manager")
        self.as_user("sysadmin")
        self.assertFalse(access.get_context().has_access)
        self.assertFalse(frappe.has_permission("TC Ticket", "read", user=self.w.users["sysadmin"]))
        self.assertFalse(frappe.has_permission("TC Role Grant", "read", user=self.w.users["sysadmin"]))
