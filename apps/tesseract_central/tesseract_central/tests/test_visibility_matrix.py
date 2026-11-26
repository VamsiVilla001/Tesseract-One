"""Who can see what. Every assertion goes through `visible_to`, which also asserts that the list
endpoint and the document-level check agree (single scope predicate)."""
import frappe

from tesseract_central.permissions import access
from tesseract_central.permissions import roles as R
from tesseract_central.seed.synthetic import grant
from tesseract_central.tc_ticketing import queries, service
from tesseract_central.tests.base import TCTestCase
from tesseract_central.utils.common import TCForbidden, TCNotFound

ALL_INTERNAL = [
    "ceo", "hod_eng_t", "hod_eng_s", "mgr", "eng_a", "eng_b", "eng_s", "shared", "content_a", "ixg_a", "reviewer", "pm",
    "outsider", "auditor", "tmgr", "casehandler", "orgadmin", "configurator",
]


class TestVisibilityMatrix(TCTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        w = cls.w
        mk = cls.create_as
        cls.make_type("org-wide", "Organisation")
        cls.t_unit = mk("content_a")
        cls.t_org = mk("content_a", ticket_type="org-wide", visibility="Organisation")
        cls.t_part = mk("content_a", visibility="Participants")
        cls.t_restricted = mk("content_a", visibility="Restricted")
        cls.t_skwad = mk(
            "shared", responsible_org=w.orgs["SKWAD"], responsible_unit_scope=cls.eng_scope_skwad, requesting_org=w.orgs["SKWAD"]
        )
        cls.t_project = mk(
            "content_a", project=w.projects["PRJ-A1"], visibility="Project", ticket_type="change-request",
            responsible_unit_scope=None, custom_fields={"scope_impact": "none"}, acceptance_criteria="ok",
        )

    # ------------------------------------------------------------------ matrix
    def assert_matrix(self, ticket, expected_visible):
        for user in ALL_INTERNAL:
            with self.subTest(ticket=ticket, user=user):
                self.assertEqual(self.visible_to(user, ticket), user in expected_visible, f"{user} on {ticket}")

    def test_unit_visibility(self):
        self.assert_matrix(self.t_unit, {"content_a", "hod_eng_t", "eng_a", "eng_b", "shared", "ceo", "tmgr", "auditor"})

    def test_organisation_visibility(self):
        self.assert_matrix(
            self.t_org,
            {"content_a", "hod_eng_t", "eng_a", "eng_b", "shared", "ceo", "tmgr", "auditor", "mgr", "reviewer", "pm",
             "casehandler", "orgadmin", "configurator"},
        )

    def test_participants_only_visibility_still_allows_scoped_managers(self):
        self.assert_matrix(self.t_part, {"content_a", "hod_eng_t", "ceo", "tmgr", "auditor"})

    def test_restricted_hides_from_leadership_and_managers(self):
        self.assert_matrix(self.t_restricted, {"content_a"})

    def test_restricted_case_handler_grant_is_case_scoped(self):
        case = self.create_as("content_a", visibility="Restricted")
        other = self.create_as("content_a", visibility="Restricted")
        self.assertFalse(self.visible_to("casehandler", case))
        frappe.set_user("Administrator")
        grant(self.w, "casehandler", R.ROLE_CASE_HANDLER, "Case", case_ticket=case)
        access.invalidate()
        self.assertTrue(self.visible_to("casehandler", case))
        self.assertFalse(self.visible_to("casehandler", other))  # only that one case
        self.assertFalse(self.visible_to("casehandler", self.t_part))

    def test_other_business_unit_is_isolated(self):
        self.assert_matrix(self.t_skwad, {"shared", "hod_eng_s", "eng_s", "ceo", "casehandler"} - {"casehandler"})

    def test_project_visibility_and_project_manager(self):
        self.assert_matrix(self.t_project, {"content_a", "pm", "ceo"} | ({"auditor"}))

    def test_slack_only_and_unresolved_identities_have_no_access(self):
        for key in ("slack_only", "quarantined"):
            ctx = access.get_context(self.w.users[key])
            self.assertFalse(ctx.has_access, key)
            self.assertEqual(access.ticket_scope_sql(ctx), "0")
        # even a verified-looking user record without a verified TC person gets nothing
        self.as_user("slack_only")
        with self.assertRaises(TCForbidden):
            queries.list_tickets()
        with self.assertRaises(TCForbidden):
            queries.get_ticket(self.t_unit)

    def test_guessed_ids_do_not_leak_existence(self):
        self.as_user("outsider")
        with self.assertRaises(TCNotFound) as hidden:
            queries.get_ticket(self.t_unit)
        with self.assertRaises(TCNotFound) as missing:
            queries.get_ticket("TC-9999999")
        self.assertEqual(str(hidden.exception).split("Ticket")[0], str(missing.exception).split("Ticket")[0])
        self.assertEqual(hidden.exception.__class__, missing.exception.__class__)

    def test_search_counts_autocomplete_and_export_are_scoped_identically(self):
        self.as_user("outsider")
        needle = self.t_unit  # exact display key
        self.assertEqual(queries.list_tickets({}, "all", needle)["total"], 0)
        self.assertEqual(queries.suggest(needle), [])
        self.assertEqual([r for r in queries.export_rows(search=needle)], [])
        self.as_user("eng_a")
        self.assertEqual(queries.list_tickets({}, "all", needle)["total"], 1)
        self.assertEqual(len(queries.suggest(needle)), 1)
        self.assertEqual(len(queries.export_rows(search=needle)), 1)

    def test_get_list_hook_matches_scope_for_generic_list_views(self):
        self.as_user("outsider")
        names = {r.name for r in frappe.get_list("TC Ticket", fields=["name"], limit=500)}
        self.assertNotIn(self.t_unit, names)
        self.as_user("eng_a")
        names = {r.name for r in frappe.get_list("TC Ticket", fields=["name"], limit=500)}
        self.assertIn(self.t_unit, names)
        self.assertNotIn(self.t_restricted, names)

    def test_administrator_is_not_a_business_user(self):
        frappe.set_user("Administrator")
        ctx = access.get_context("Administrator")
        self.assertFalse(ctx.has_access)
        with self.assertRaises(TCForbidden):
            queries.list_tickets()

    def test_manager_sees_subordinates_work_but_not_private_records(self):
        mine = self.create_as("content_a", visibility="Unit")
        private = self.create_as("content_a", visibility="Participants")
        for t in (mine, private):
            self.as_user("hod_eng_t")
            service.assign(t, self.person("eng_a"), self.version(t))
        self.assertTrue(self.visible_to("mgr", mine))  # eng_a reports to mgr
        self.assertFalse(self.visible_to("mgr", private))  # Participants-only is never opened by a reporting line
        self.assertFalse(self.visible_to("eng_b", private))

    def test_conflict_exclusion_overrides_every_other_grant(self):
        t = self.create_as("content_a", ticket_type="org-wide", visibility="Organisation")
        self.assertTrue(self.visible_to("hod_eng_t", t))
        self.as_user("tmgr")  # a manager with authority records the conflict
        service.add_participant(t, self.person("hod_eng_t"), "Excluded (Conflict)", "subject of complaint", self.version(t))
        self.assertFalse(self.visible_to("hod_eng_t", t))
        self.assertTrue(self.visible_to("ceo", t))

    def test_cannot_exclude_the_active_owner_or_requester(self):
        t = self.create_as("content_a")
        self.as_user("hod_eng_t")
        with self.assertRaises(Exception):
            service.add_participant(t, self.person("content_a"), "Excluded (Conflict)", "x", self.version(t))

    def test_watcher_grants_no_access(self):
        t = self.create_as("content_a", visibility="Participants")
        self.as_user("hod_eng_t")
        service.add_participant(t, self.person("outsider"), "Watcher", None, self.version(t))
        self.assertFalse(self.visible_to("outsider", t))

    def test_contributor_grants_access(self):
        t = self.create_as("content_a", visibility="Participants")
        self.as_user("hod_eng_t")
        service.add_participant(t, self.person("outsider"), "Contributor", None, self.version(t))
        self.assertTrue(self.visible_to("outsider", t))

    def test_expired_membership_loses_access_immediately(self):
        from tesseract_central.seed.synthetic import make_person

        frappe.set_user("Administrator")
        make_person(self.w, "temp_member", "Synthetic Temp Member", orgs=["TESSERACT"])
        t = self.create_as("content_a", ticket_type="org-wide", visibility="Organisation")
        self.assertTrue(self.visible_to("temp_member", t))
        frappe.db.sql(
            "update `tabTC Organisation Membership` set valid_to = date_sub(curdate(), interval 1 day) where person=%s", self.person("temp_member")
        )
        access.invalidate()
        self.assertFalse(self.visible_to("temp_member", t))

    def test_organisation_switcher_scopes_results(self):
        shared_ctx = access.get_context(self.w.users["shared"])
        self.assertEqual(len(shared_ctx.org_ids), 3)  # one identity, three authorised workspaces
        self.as_user("shared")
        rows_skwad = {r.name for r in queries.list_tickets({}, "all", None, "modified desc", 1, 100, self.w.orgs["SKWAD"])["rows"]}
        rows_tess = {r.name for r in queries.list_tickets({}, "all", None, "modified desc", 1, 100, self.w.orgs["TESSERACT"])["rows"]}
        rows_all = {r.name for r in queries.list_tickets({}, "all", None, "modified desc", 1, 100)["rows"]}
        self.assertIn(self.t_skwad, rows_skwad)
        self.assertNotIn(self.t_unit, rows_skwad)
        self.assertIn(self.t_unit, rows_tess)
        self.assertNotIn(self.t_skwad, rows_tess)
        self.assertTrue({self.t_skwad, self.t_unit} <= rows_all)

    def test_cannot_switch_to_an_organisation_without_active_membership(self):
        self.as_user("eng_a")
        with self.assertRaises(TCForbidden):
            queries.list_tickets({}, "all", None, "modified desc", 1, 25, self.w.orgs["SKWAD"])

    def test_multiple_hods_are_scope_limited(self):
        t_ctx, s_ctx = access.get_context(self.w.users["hod_eng_t"]), access.get_context(self.w.users["hod_eng_s"])
        self.assertEqual(t_ctx.lead_scope_ids, frozenset(access.expand_scopes([self.eng_scope])))
        self.assertTrue(t_ctx.lead_scope_ids.isdisjoint(s_ctx.lead_scope_ids))

    def test_sort_and_filter_parameters_are_whitelisted(self):
        self.as_user("ceo")
        with self.assertRaises(Exception):
            queries.list_tickets({}, "all", None, "name; drop table tabUser")
        r = queries.list_tickets({"status": "open'; --"}, "all")
        self.assertEqual(r["total"], 0)  # bound parameter, no injection
        r = queries.list_tickets({}, "all", "%_%")
        self.assertIsInstance(r["total"], int)
