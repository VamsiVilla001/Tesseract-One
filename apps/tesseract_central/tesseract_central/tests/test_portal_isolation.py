"""Client isolation: client A cannot read client B, internal notes, or hidden relatives, over any channel."""
import frappe

from tesseract_central.api import portal
from tesseract_central.permissions import access
from tesseract_central.tc_ticketing import queries, service
from tesseract_central.tests.base import TCTestCase
from tesseract_central.utils.common import TCForbidden, TCNotFound, TCValidationError


class TestPortalIsolation(TCTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        w = cls.w
        make = lambda proj, **o: cls.create_as("pm", ticket_type="design-request", project=w.projects[proj], visibility="Project", **o)  # noqa: E731
        cls.a1 = make("PRJ-A1", responsible_unit_scope=None)
        cls.a2 = make("PRJ-A2", responsible_unit_scope=None)
        cls.b1 = make("PRJ-B1", responsible_unit_scope=None)
        cls.unpublished = make("PRJ-A1", responsible_unit_scope=None)
        frappe.set_user(w.users["ceo"])  # leadership operational authority publishes explicitly
        access.invalidate()
        for t in (cls.a1, cls.a2, cls.b1):
            v = frappe.db.get_value("TC Ticket", t, "version")
            service.set_client_visibility(t, True, "approved for client view", v)

    def portal_as(self, key, fn, *a, **kw):
        frappe.set_user(self.w.users[key])
        access.invalidate()
        return fn(*a, **kw)

    def names(self, key):
        return {r["name"] for r in self.portal_as(key, portal.list_tickets)["rows"]}

    def test_each_client_sees_only_their_published_scope(self):
        self.assertEqual(self.names("client_a_user"), {self.a1})  # project-scoped member
        self.assertEqual(self.names("client_a_admin"), {self.a1, self.a2})  # admin: all projects of CLIENT-A
        self.assertEqual(self.names("client_b_user"), {self.b1})

    def test_unpublished_tickets_are_invisible_even_inside_scope(self):
        self.assertNotIn(self.unpublished, self.names("client_a_admin"))
        with self.assertRaises(TCNotFound):
            self.portal_as("client_a_admin", portal.get, self.unpublished)

    def test_guessed_id_is_indistinguishable_from_missing(self):
        with self.assertRaises(TCNotFound) as other_client:
            self.portal_as("client_a_user", portal.get, self.b1)
        with self.assertRaises(TCNotFound) as missing:
            self.portal_as("client_a_user", portal.get, "TC-9999999")
        with self.assertRaises(TCNotFound) as out_of_project:
            self.portal_as("client_a_user", portal.get, self.a2)
        self.assertEqual(str(other_client.exception), str(missing.exception).replace("TC-9999999", self.b1))
        self.assertEqual(type(out_of_project.exception), type(missing.exception))

    def test_search_cannot_reveal_other_clients(self):
        subj = frappe.db.get_value("TC Ticket", self.b1, "subject")
        res = self.portal_as("client_a_admin", portal.list_tickets, search=subj)
        self.assertEqual(res["total"], 0)
        self.assertEqual(res["rows"], [])

    def test_internal_comments_never_reach_clients_but_external_do(self):
        frappe.set_user(self.w.users["pm"])
        access.invalidate()
        service.add_comment(self.a1, "INTERNAL-ONLY secret note", "Internal")
        service.add_comment(self.a1, "Hello client, update coming", "External")
        d = self.portal_as("client_a_user", portal.get, self.a1)
        bodies = " ".join(c["body"] for c in d["comments"])
        self.assertIn("Hello client", bodies)
        self.assertNotIn("INTERNAL-ONLY", bodies)
        self.assertTrue(all(c["author_label"] in ("You", "Support team") for c in d["comments"]))  # no employee identities

    def test_projection_exposes_no_internal_structures(self):
        d = self.portal_as("client_a_user", portal.get, self.a1)
        for forbidden in ("events", "approvals", "assignments", "participants", "metrics", "accountable_owner", "requester",
                          "responsible_org", "custom_fields", "actions", "viewer"):
            self.assertNotIn(forbidden, d)
        listed = self.portal_as("client_a_user", portal.list_tickets)["rows"][0]
        self.assertNotIn("accountable_owner", listed)
        self.assertNotIn("requester", listed)

    def test_hidden_child_titles_are_not_shown(self):
        frappe.set_user(self.w.users["pm"])
        access.invalidate()
        child = service.create_ticket(self.ticket_data(project=self.w.projects["PRJ-A1"], visibility="Project", responsible_unit_scope=None,
                                                       subject="CONFIDENTIAL internal child", parent_ticket=None))["ticket"]
        service.add_relationship(self.a1, child, "parent_of", frappe.db.get_value("TC Ticket", self.a1, "version"))
        d = self.portal_as("client_a_user", portal.get, self.a1)
        self.assertEqual(d["related"], [])
        self.assertNotIn("CONFIDENTIAL", str(d))

    def test_revoking_publication_removes_access_immediately(self):
        t = self.create_as("pm", ticket_type="design-request", project=self.w.projects["PRJ-A1"], visibility="Project", responsible_unit_scope=None)
        frappe.set_user(self.w.users["ceo"])
        access.invalidate()
        service.set_client_visibility(t, True, "publish", frappe.db.get_value("TC Ticket", t, "version"))
        self.assertIn(t, self.names("client_a_user"))
        frappe.set_user(self.w.users["ceo"])
        service.set_client_visibility(t, False, "retract", frappe.db.get_value("TC Ticket", t, "version"))
        self.assertNotIn(t, self.names("client_a_user"))

    def test_publication_rules(self):
        t = self.create_as("pm", ticket_type="task", project=self.w.projects["PRJ-A1"], visibility="Project", responsible_unit_scope=None)
        frappe.set_user(self.w.users["ceo"])
        access.invalidate()
        with self.assertRaises(TCValidationError):  # task type does not allow client visibility
            service.set_client_visibility(t, True, "x", frappe.db.get_value("TC Ticket", t, "version"))
        frappe.set_user(self.w.users["eng_a"])
        access.invalidate()
        with self.assertRaises((TCForbidden, TCNotFound)):  # no authority
            service.set_client_visibility(self.a1, False, "x", frappe.db.get_value("TC Ticket", self.a1, "version"))

    def test_clients_cannot_use_internal_apis_or_generic_doctype_access(self):
        frappe.set_user(self.w.users["client_a_admin"])
        access.invalidate()
        for fn, args in ((queries.list_tickets, ()), (queries.get_ticket, (self.a1,)), (queries.my_work, ()), (queries.suggest, ("x",))):
            with self.assertRaises(TCForbidden if fn is not queries.get_ticket else (TCForbidden, TCNotFound)):
                fn(*args)
        with self.assertRaises(TCForbidden):
            service.create_ticket(self.ticket_data())
        with self.assertRaises(TCForbidden):
            service.add_comment(self.a1, "hi", "External")
        self.assertFalse(frappe.has_permission("TC Ticket", "read", user=self.w.users["client_a_admin"]))
        self.assertFalse(frappe.has_permission("TC Ticket Comment", "read", user=self.w.users["client_a_admin"]))

    def test_internal_staff_cannot_use_the_portal_api(self):
        with self.assertRaises(TCForbidden):
            self.portal_as("pm", portal.list_tickets)

    def test_client_admin_scope_cannot_exceed_delegated_scope(self):
        with self.assertRaises(TCValidationError):  # a plain member cannot be all-projects
            frappe.get_doc({"doctype": "TC Client Membership", "person": self.w.people["client_a_user"], "external_organisation": self.w.clients["CLIENT-A"],
                            "client_role": "Client Member", "all_projects": 1}).insert()
        with self.assertRaises(TCValidationError):  # project must belong to the same client
            frappe.get_doc({"doctype": "TC Client Membership", "person": self.w.people["client_a_user"], "external_organisation": self.w.clients["CLIENT-A"],
                            "client_role": "Client Member", "projects": [{"project": self.w.projects["PRJ-B1"]}]}).insert()

    def test_internal_employee_membership_does_not_grant_client_access(self):
        self.assertFalse(access.get_context(self.w.users["pm"]).is_client)
        self.assertFalse(access.get_context(self.w.users["client_a_user"]).internal)
