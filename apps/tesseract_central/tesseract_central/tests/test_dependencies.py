"""Slice 2: parent/child, dependencies, waivers, loop prevention, cross-link visibility."""
import frappe

from tesseract_central.tc_ticketing import queries, service
from tesseract_central.tests.base import TCTestCase
from tesseract_central.utils.common import TCForbidden, TCInvalidTransition, TCNotFound, TCValidationError


class TestDependencies(TCTestCase):
    def link(self, parent, child, user="hod_eng_t", relation="parent_of", mandatory=True):
        self.as_user(user)
        return service.add_relationship(parent, child, relation, self.version(parent), mandatory=mandatory)

    def test_parent_cannot_resolve_or_close_with_unresolved_mandatory_child(self):
        parent, child = self.mk("content_a")["ticket"], self.mk("content_a")["ticket"]
        self.link(parent, child)
        self.to_review(parent)
        self.as_user("reviewer")
        with self.assertRaises(TCInvalidTransition) as cm:
            service.transition(parent, "approve", self.version(parent))
        self.assertEqual(self.status(parent), "review")
        self.assertIn("Mandatory child", str(cm.exception))
        self.resolve(child, owner="eng_b")
        self.do("reviewer", parent, "approve")
        self.assertEqual(self.status(parent), "resolved")
        self.do("content_a", parent, "close")
        self.assertEqual(self.status(parent), "closed")

    def test_authorised_waiver_allows_closure_and_is_audited(self):
        parent, child = self.mk("content_a")["ticket"], self.mk("content_a")["ticket"]
        rel = self.link(parent, child)["relationship"]
        self.to_review(parent)
        self.as_user("eng_a")  # the owner is not a manager: no authority to waive
        with self.assertRaises(TCForbidden):
            service.waive_relationship(rel, "skip it", self.version(parent))
        self.as_user("hod_eng_t")
        with self.assertRaises(TCValidationError):
            service.waive_relationship(rel, "", self.version(parent))
        service.waive_relationship(rel, "scope reduced by client", self.version(parent))
        self.do("reviewer", parent, "approve")
        self.assertEqual(self.status(parent), "resolved")
        ev = [e for e in queries.get_ticket(parent)["events"] if e["event_type"] == "relationship_waived"]
        self.assertEqual(ev[0]["reason"], "scope reduced by client")

    def test_optional_child_does_not_block(self):
        parent, child = self.mk("content_a")["ticket"], self.mk("content_a")["ticket"]
        self.link(parent, child, mandatory=False)
        self.resolve(parent)
        self.assertEqual(self.status(parent), "resolved")

    def test_cancelled_mandatory_child_does_not_count_as_delivered(self):
        parent, child = self.mk("content_a")["ticket"], self.mk("content_a")["ticket"]
        self.link(parent, child)
        self.do("content_a", child, "cancel", reason="no longer needed")
        self.to_review(parent)
        self.as_user("reviewer")
        with self.assertRaises(TCInvalidTransition):
            service.transition(parent, "approve", self.version(parent))

    def test_loops_self_links_and_second_parent_rejected(self):
        a, b, c = (self.mk("content_a")["ticket"] for _ in range(3))
        self.link(a, b)
        self.link(b, c)
        with self.assertRaises(TCValidationError):
            self.link(c, a)  # a > b > c > a
        with self.assertRaises(TCValidationError):
            self.link(a, a)
        with self.assertRaises(TCValidationError):
            self.link(c, b)  # b already has a parent
        with self.assertRaises(TCValidationError):
            self.link(a, b)  # duplicate
        self.link(a, b, relation="blocks")
        with self.assertRaises(TCValidationError):
            self.link(b, a, relation="blocks")  # blocking cycle

    def test_only_owner_or_manager_can_change_relationships(self):
        a, b = self.mk("content_a")["ticket"], self.mk("content_a")["ticket"]
        with self.assertRaises(TCForbidden):
            self.link(a, b, user="eng_b")

    def test_cannot_link_to_a_ticket_you_cannot_see(self):
        a = self.mk("content_a")["ticket"]
        hidden = self.mk("content_a", visibility="Restricted")["ticket"]
        with self.assertRaises(TCNotFound):
            self.link(a, hidden, user="hod_eng_t")

    def test_hidden_relatives_are_omitted_from_detail(self):
        parent = self.mk("content_a")["ticket"]
        child = self.mk("content_a", visibility="Participants")["ticket"]
        self.as_user("hod_eng_t")
        service.add_relationship(parent, child, "parent_of", self.version(parent))
        seen_by_hod = {r["other"]["name"] for r in queries.get_ticket(parent)["relationships"]}
        self.assertIn(child, seen_by_hod)
        # eng_b sees the Unit-visible parent but not the Participants-only child
        self.as_user("eng_b")
        seen = {r["other"]["name"] for r in queries.get_ticket(parent)["relationships"]}
        self.assertNotIn(child, seen)

    def test_open_blocker_prevents_review_and_unblock(self):
        blocker, blocked = self.mk("content_a")["ticket"], self.mk("content_a")["ticket"]
        self.link(blocker, blocked, relation="blocks")
        self.assign_and_accept(blocked, owner="eng_b")
        self.as_user("eng_b")
        with self.assertRaises(TCInvalidTransition):
            service.transition(blocked, "submit_review", self.version(blocked), evidence="done")
        self.do("eng_b", blocked, "block", reason="waiting on blocker")
        with self.assertRaises(TCInvalidTransition):
            self.do("eng_b", blocked, "unblock")
        self.resolve(blocker)
        self.do("eng_b", blocked, "unblock")
        self.assertEqual(self.status(blocked), "in_progress")

    def test_create_child_in_one_step(self):
        parent = self.mk("content_a")["ticket"]
        self.assign_and_accept(parent)
        self.as_user("eng_a")
        child = service.create_ticket(self.ticket_data(parent_ticket=parent, subject="child via create"))["ticket"]
        rels = queries.get_ticket(parent)["relationships"]
        self.assertEqual([(r["relation_type"], r["other"]["name"]) for r in rels], [("parent_of", child)])

    def test_only_parent_owner_or_manager_can_attach_children_on_create(self):
        parent = self.mk("content_a")["ticket"]
        self.as_user("eng_b")  # can see the parent (same unit) but has no authority over it
        with self.assertRaises(TCForbidden):
            service.create_ticket(self.ticket_data(parent_ticket=parent))
        self.assertEqual(frappe.db.count("TC Ticket Relationship", {"ticket": parent}), 0)
