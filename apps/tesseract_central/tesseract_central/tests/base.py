"""Shared test fixtures. All data is synthetic (seed.synthetic)."""
from __future__ import annotations

import frappe
from frappe.tests.utils import FrappeTestCase

from tesseract_central.permissions import access
from tesseract_central.seed.synthetic import build_world
from tesseract_central.tc_ticketing import queries, service


class TCTestCase(FrappeTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        frappe.flags.in_test = True
        frappe.set_user("Administrator")
        cls.w = build_world()
        cls.S = cls.w.orgs["TESSERACT"]
        cls.eng_scope = cls.w.scopes[("Engineering", "TESSERACT")]
        cls.eng_scope_skwad = cls.w.scopes[("Engineering", "SKWAD")]
        cls._n = 0

    @classmethod
    def make_type(cls, code, default_visibility="Unit", fields=None, **extra):
        """Publish a synthetic ticket type (schema v1) pinned to the baseline workflow."""
        if not frappe.db.exists("TC Ticket Type", code):
            frappe.get_doc({"doctype": "TC Ticket Type", "type_code": code, "type_label": code, "category": "work", "is_active": 1}).insert(ignore_permissions=True)
        v = frappe.get_doc(
            {"doctype": "TC Ticket Type Version", "ticket_type": code, "version": 1, "status": "Draft", "workflow": "tc-standard-v1",
             "default_visibility": default_visibility, "fields": fields or [], **extra}
        ).insert(ignore_permissions=True)
        v.status = "Published"
        v.save(ignore_permissions=True)
        return code

    def setUp(self):
        frappe.set_user("Administrator")

    def tearDown(self):
        frappe.set_user("Administrator")

    # --- helpers ---------------------------------------------------------------
    def as_user(self, key):
        frappe.set_user(self.w.users[key])
        access.invalidate()  # contexts are cached per user; keep tests deterministic
        return self.w.people[key]

    def person(self, key):
        return self.w.people[key]

    @classmethod
    def build_ticket_data(cls, **over):
        cls._n += 1
        data = {
            "ticket_type": "task",
            "subject": f"Synthetic ticket {cls._n}",
            "description": "<p>do the thing</p>",
            "responsible_org": cls.S,
            "responsible_unit_scope": cls.eng_scope,
            "visibility": "Unit",
        }
        data.update(over)
        return data

    def ticket_data(self, **over):
        return type(self).build_ticket_data(**over)

    @classmethod
    def create_as(cls, user, **over):
        """Create + submit a ticket as `user` (usable from setUpClass); returns the ticket name."""
        frappe.set_user(cls.w.users[user])
        access.invalidate()
        return service.create_ticket(cls.build_ticket_data(**over))["ticket"]

    def mk(self, user="content_a", **over):
        """Create + submit a ticket as `user`; returns the service summary."""
        self.as_user(user)
        return service.create_ticket(self.ticket_data(**over))

    def get(self, user, ticket):
        self.as_user(user)
        return queries.get_ticket(ticket)

    def version(self, ticket):
        return frappe.db.get_value("TC Ticket", ticket, "version")

    def status(self, ticket):
        return frappe.db.get_value("TC Ticket", ticket, "status")

    def do(self, user, ticket, action, **kw):
        self.as_user(user)
        return service.transition(ticket, action, self.version(ticket), **kw)

    def assign_and_accept(self, ticket, manager="hod_eng_t", owner="eng_a"):
        self.as_user(manager)
        service.assign(ticket, self.person(owner), self.version(ticket))
        self.do(owner, ticket, "accept")

    def visible_to(self, user, ticket) -> bool:
        self.as_user(user)
        ctx = access.get_context()
        listed = {r.name for r in queries.list_tickets({}, "all", None, "modified desc", 1, 100)["rows"]} if ctx.internal else set()
        doc_level = access.can_view_ticket(ctx, ticket)
        # list endpoint and document-level check must always agree
        assert (ticket in listed) == doc_level, f"list/doc disagreement for {user} on {ticket}"
        return doc_level

    def to_review(self, ticket, owner="eng_a", manager="hod_eng_t", reviewer="reviewer"):
        """Drive a ticket to Review with `reviewer` as the pending approver."""
        self.assign_and_accept(ticket, manager, owner)
        self.as_user(manager)
        service.add_participant(ticket, self.person(reviewer), "Reviewer", None, self.version(ticket))
        self.do(owner, ticket, "submit_review", evidence="done")

    def resolve(self, ticket, owner="eng_a", manager="hod_eng_t", reviewer="reviewer"):
        self.to_review(ticket, owner, manager, reviewer)
        self.do(reviewer, ticket, "approve")
