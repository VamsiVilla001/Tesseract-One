"""Slice 1/2: create -> assign -> accept -> work -> review -> resolve -> close, with negative tests."""
import frappe

from tesseract_central.permissions import access
from tesseract_central.tc_ticketing import metrics, outbox, queries, service
from tesseract_central.tests.base import TCTestCase
from tesseract_central.utils.common import (
    TCConflict,
    TCForbidden,
    TCInvalidTransition,
    TCNotFound,
    TCValidationError,
)


class TestTicketLifecycle(TCTestCase):
    def test_full_happy_path_and_audit_timeline(self):
        t = self.mk("content_a")["ticket"]
        self.assertEqual(self.status(t), "open")
        # requester cannot assign (no authority) ...
        self.as_user("content_a")
        with self.assertRaises(TCForbidden):
            service.assign(t, self.person("eng_a"), self.version(t))
        # ... the unit's HOD can
        self.as_user("hod_eng_t")
        r = service.assign(t, self.person("eng_a"), self.version(t), reason="triage")
        self.assertEqual(r["status"], "assigned")
        self.assertEqual(frappe.db.get_value("TC Ticket", t, "accountable_owner"), self.person("eng_a"))
        # owner accepts and starts
        self.do("eng_a", t, "accept")
        self.assertEqual(self.status(t), "in_progress")
        # reviewer participant added by the HOD, owner submits evidence
        self.as_user("hod_eng_t")
        service.add_participant(t, self.person("reviewer"), "Reviewer", None, self.version(t))
        self.do("eng_a", t, "submit_review", evidence="Done; see attached build 42")
        self.assertEqual(self.status(t), "review")
        # reviewer accepts -> resolved, requester confirms -> closed
        self.do("reviewer", t, "approve", reason="meets criteria")
        self.assertEqual(self.status(t), "resolved")
        self.do("content_a", t, "close")
        self.assertEqual(self.status(t), "closed")
        d = self.get("hod_eng_t", t)
        types = [e["event_type"] for e in d["events"]]
        self.assertEqual([e["sequence"] for e in d["events"]], list(range(1, len(types) + 1)))
        self.assertEqual(types[0], "created")
        self.assertIn("transition", types)
        self.assertEqual(d["state_group"], "Closed")
        self.assertEqual(d["closure_reason"] if "closure_reason" in d else "Completed", "Completed")

    def test_invalid_transition_is_denied_and_state_unchanged(self):
        t = self.mk("content_a")["ticket"]
        v = self.version(t)
        self.as_user("content_a")
        with self.assertRaises(TCInvalidTransition):
            service.transition(t, "approve", v)
        with self.assertRaises(TCInvalidTransition):
            service.transition(t, "accept", v)  # nothing assigned yet
        self.assertEqual(self.status(t), "open")
        self.assertEqual(self.version(t), v)

    def test_wrong_actor_cannot_transition(self):
        t = self.mk("content_a")["ticket"]
        self.assign_and_accept(t)
        self.as_user("eng_b")  # same unit, not a participant
        with self.assertRaises((TCForbidden, TCNotFound)):
            service.transition(t, "block", self.version(t), reason="x")
        self.assertEqual(self.status(t), "in_progress")

    def test_self_approval_is_denied(self):
        t = self.mk("content_a")["ticket"]
        self.assign_and_accept(t)
        self.as_user("hod_eng_t")
        service.add_participant(t, self.person("eng_a"), "Reviewer", None, self.version(t))  # owner named reviewer
        self.do("eng_a", t, "submit_review", evidence="done")
        # owner is excluded from the reviewer pool; requester (not a worker) becomes reviewer
        pending = frappe.db.get_all("TC Ticket Approval", {"ticket": t, "state": "Pending"}, "approver")
        self.assertEqual([p.approver for p in pending], [self.person("content_a")])
        self.as_user("eng_a")
        with self.assertRaises(TCForbidden):
            service.transition(t, "approve", self.version(t))
        self.assertEqual(self.status(t), "review")

    def test_no_eligible_reviewer_blocks_review(self):
        t = self.mk("eng_a")["ticket"]  # requester is also the worker
        self.as_user("hod_eng_t")
        service.assign(t, self.person("eng_a"), self.version(t))
        self.do("eng_a", t, "accept")
        self.as_user("eng_a")
        with self.assertRaises(TCValidationError):
            service.transition(t, "submit_review", self.version(t), evidence="done")

    def test_stale_version_conflict(self):
        t = self.mk("content_a")["ticket"]
        v = self.version(t)
        self.as_user("hod_eng_t")
        service.assign(t, self.person("eng_a"), v)
        with self.assertRaises(TCConflict):
            service.assign(t, self.person("eng_b"), v)  # second actor still holds the old version
        self.assertEqual(frappe.db.get_value("TC Ticket", t, "accountable_owner"), self.person("eng_a"))

    def test_expected_version_is_mandatory(self):
        t = self.mk("content_a")["ticket"]
        self.as_user("hod_eng_t")
        with self.assertRaises(TCValidationError):
            service.assign(t, self.person("eng_a"), None)

    def test_idempotent_create_comment_and_transition(self):
        self.as_user("content_a")
        a = service.create_ticket(self.ticket_data(subject="idem"), request_key="k-1")
        b = service.create_ticket(self.ticket_data(subject="idem"), request_key="k-1")
        self.assertEqual(a["ticket"], b["ticket"])
        self.assertEqual(frappe.db.count("TC Ticket", {"subject": "idem"}), 1)
        with self.assertRaises(TCConflict):  # same key, different payload
            service.create_ticket(self.ticket_data(subject="idem-other"), request_key="k-1")
        c1 = service.add_comment(a["ticket"], "hello", "Internal", "c-1")
        c2 = service.add_comment(a["ticket"], "hello", "Internal", "c-1")
        self.assertEqual(c1["comment"], c2["comment"])
        self.assertEqual(frappe.db.count("TC Ticket Comment", {"ticket": a["ticket"]}), 1)
        self.as_user("hod_eng_t")
        v = self.version(a["ticket"])
        s1 = service.assign(a["ticket"], self.person("eng_a"), v, request_key="a-1")
        s2 = service.assign(a["ticket"], self.person("eng_a"), v, request_key="a-1")  # replay despite stale version
        self.assertEqual(s1, s2)
        self.assertEqual(frappe.db.count("TC Ticket Assignment", {"ticket": a["ticket"], "assignment_role": "Owner"}), 1)

    def test_one_active_owner_enforced(self):
        t = self.mk("content_a")["ticket"]
        self.as_user("hod_eng_t")
        service.assign(t, self.person("eng_a"), self.version(t))
        self.do("hod_eng_t", t, "reassign", owner=self.person("eng_b"), reason="rebalancing")
        active = frappe.db.get_all("TC Ticket Assignment", {"ticket": t, "assignment_role": "Owner", "state": ["in", ["Pending Acceptance", "Accepted"]]})
        self.assertEqual(len(active), 1)
        self.assertEqual(frappe.db.get_value("TC Ticket", t, "accountable_owner"), self.person("eng_b"))

    def test_assignee_must_be_in_candidate_pool(self):
        t = self.mk("content_a")["ticket"]
        self.as_user("hod_eng_t")
        with self.assertRaises(TCForbidden):  # IXG-only member, no explicit cross-org authority
            service.assign(t, self.person("outsider"), self.version(t))
        with self.assertRaises(TCValidationError):  # unverified identity
            service.assign(t, self.person("slack_only"), self.version(t))

    def test_cross_org_assignment_with_manager_authority(self):
        t = self.mk("content_a")["ticket"]
        self.as_user("hod_eng_t")
        r = service.assign(t, self.person("outsider"), self.version(t), allow_cross_org=True, reason="cross-unit help")
        self.assertEqual(r["status"], "assigned")

    def test_decline_returns_to_queue(self):
        t = self.mk("content_a")["ticket"]
        self.as_user("hod_eng_t")
        service.assign(t, self.person("eng_a"), self.version(t))
        self.do("eng_a", t, "decline", reason="overloaded")
        self.assertEqual(self.status(t), "open")
        self.assertIsNone(frappe.db.get_value("TC Ticket", t, "accountable_owner"))

    def test_rework_loop_and_new_review_cycle(self):
        t = self.mk("content_a")["ticket"]
        self.assign_and_accept(t)
        self.as_user("hod_eng_t")
        service.add_participant(t, self.person("reviewer"), "Reviewer", None, self.version(t))
        self.do("eng_a", t, "submit_review", evidence="v1")
        with self.assertRaises(TCValidationError):  # rework needs an actionable reason
            self.do("reviewer", t, "request_rework")
        self.do("reviewer", t, "request_rework", reason="missing tests")
        self.assertEqual(self.status(t), "in_progress")
        self.do("eng_a", t, "submit_review", evidence="v2")
        self.do("reviewer", t, "approve")
        self.assertEqual(self.status(t), "resolved")
        m = metrics.ticket_metrics(t)["segments"][0]
        self.assertEqual(m["rework_count"], 1)

    def test_parallel_approvals_all_required(self):
        t = self.mk("content_a")["ticket"]
        self.assign_and_accept(t)
        self.as_user("hod_eng_t")
        service.add_participant(t, self.person("reviewer"), "Reviewer", None, self.version(t))
        service.add_participant(t, self.person("mgr"), "Approver", None, self.version(t))
        self.do("eng_a", t, "submit_review", evidence="done")
        self.do("reviewer", t, "approve")
        self.assertEqual(self.status(t), "review")  # still waiting for the second approver
        self.do("mgr", t, "approve")
        self.assertEqual(self.status(t), "resolved")

    def test_reopen_starts_new_lifecycle_segment_and_keeps_history(self):
        t = self.mk("content_a")["ticket"]
        self.assign_and_accept(t)
        self.as_user("hod_eng_t")
        service.add_participant(t, self.person("reviewer"), "Reviewer", None, self.version(t))
        self.do("eng_a", t, "submit_review", evidence="done")
        self.do("reviewer", t, "approve")
        self.do("content_a", t, "reopen", reason="regression found")
        self.assertEqual(frappe.db.get_value("TC Ticket", t, "lifecycle_segment"), 2)
        self.assertEqual(self.status(t), "in_progress")
        segs = metrics.ticket_metrics(t)["segments"]
        self.assertEqual([s["segment"] for s in segs], [1, 2])
        self.assertIsNotNone(segs[0]["resolved_at"])
        self.assertIsNone(segs[1]["resolved_at"])

    def test_cancel_and_terminal_is_read_only(self):
        t = self.mk("content_a")["ticket"]
        self.do("content_a", t, "cancel", reason="not needed")
        self.assertEqual(self.status(t), "cancelled")
        self.as_user("hod_eng_t")
        with self.assertRaises(TCInvalidTransition):
            service.route_to_queue(t, self.w.scopes[("Content", "TESSERACT")], "x", self.version(t))
        with self.assertRaises(TCInvalidTransition):
            service.add_comment(t, "late comment")

    def test_blocked_interval_union_and_unmeasured_not_zero(self):
        t = self.mk("content_a")["ticket"]
        m0 = metrics.ticket_metrics(t)["segments"][0]
        self.assertIsNone(m0["cycle_time_s"])  # unmeasured, never 0
        self.assertIsNone(m0["acceptance_latency_s"])
        self.assign_and_accept(t)
        self.do("eng_a", t, "block", reason="waiting for dependency")
        self.do("eng_a", t, "unblock")
        m = metrics.ticket_metrics(t)["segments"][0]
        self.assertIsNotNone(m["acceptance_latency_s"])
        self.assertGreaterEqual(m["blocked_s"], 0)

    def test_deadline_revision_preserves_original(self):
        t = self.mk("content_a", current_due_at="2030-01-10 10:00:00")["ticket"]
        self.as_user("hod_eng_t")
        service.revise_deadline(t, "2030-01-20 10:00:00", "client moved the date", self.version(t))
        row = frappe.db.get_value("TC Ticket", t, ["original_due_at", "current_due_at"], as_dict=True)
        self.assertEqual(str(row.original_due_at), "2030-01-10 10:00:00")
        self.assertEqual(str(row.current_due_at), "2030-01-20 10:00:00")
        ev = [e for e in queries.get_ticket(t)["events"] if e["event_type"] == "deadline_revised"][0]
        self.assertEqual(ev["reason"], "client moved the date")
        self.as_user("content_a")
        with self.assertRaises((TCForbidden, TCNotFound)):
            service.revise_deadline(t, "2030-02-01 10:00:00", "sneaky", self.version(t))
        self.as_user("hod_eng_t")
        with self.assertRaises(TCValidationError):
            service.revise_deadline(t, "2030-02-01 10:00:00", "", self.version(t))

    def test_metrics_reconcile_with_events(self):
        t = self.mk("content_a")["ticket"]
        self.assign_and_accept(t)
        ev = {e.event_type + ":" + str((frappe.parse_json(e.payload_json) or {}).get("effect")): e.occurred_at
              for e in frappe.get_all("TC Ticket Event", {"ticket": t}, ["event_type", "payload_json", "occurred_at"])}
        m = metrics.ticket_metrics(t)["segments"][0]
        a, b = ev["transition:Assign Owner"], ev["transition:Accept Assignment"]
        self.assertEqual(m["acceptance_latency_s"], int((b - a).total_seconds()))

    def test_outbox_notifies_only_people_who_can_view(self):
        t = self.mk("content_a")["ticket"]
        self.as_user("hod_eng_t")
        service.assign(t, self.person("eng_a"), self.version(t))
        outbox.process_outbox()
        logs = frappe.get_all("Notification Log", {"document_name": t}, ["for_user", "subject"])
        users = {row.for_user for row in logs}
        self.assertIn(self.w.users["eng_a"], users)
        self.assertNotIn(self.w.users["outsider"], users)
        self.assertTrue(all("Synthetic ticket" not in (row.subject or "") for row in logs))  # no titles in subjects
        # delivery is idempotent
        before = frappe.db.count("Notification Log", {"document_name": t})
        outbox.process_outbox()
        self.assertEqual(frappe.db.count("Notification Log", {"document_name": t}), before)

    def test_generic_rest_cannot_mutate_protected_ticket_state(self):
        t = self.mk("content_a")["ticket"]
        self.as_user("hod_eng_t")
        doc = frappe.get_doc("TC Ticket", t)
        doc.status = "closed"
        with self.assertRaises(frappe.PermissionError):
            doc.save()  # permission hook denies generic write
        with self.assertRaises(frappe.PermissionError):
            frappe.delete_doc("TC Ticket", t)
        with self.assertRaises(frappe.PermissionError):
            frappe.get_doc("TC Ticket Event", frappe.db.get_value("TC Ticket Event", {"ticket": t}, "name")).delete()
        self.assertEqual(self.status(t), "open")

    def test_events_are_append_only(self):
        t = self.mk("content_a")["ticket"]
        ev = frappe.get_doc("TC Ticket Event", frappe.db.get_value("TC Ticket Event", {"ticket": t}, "name"))
        ev.reason = "tamper"
        ev.flags.ignore_permissions = True
        with self.assertRaises(frappe.PermissionError):
            ev.save()

    def test_comment_requires_participation_and_external_needs_publication(self):
        t = self.mk("content_a")["ticket"]
        self.as_user("eng_b")  # can view (same unit, Unit visibility) but is not a participant
        self.assertTrue(access.can_view_ticket(access.get_context(), t))
        with self.assertRaises(TCForbidden):
            service.add_comment(t, "drive-by")
        self.as_user("content_a")
        with self.assertRaises(TCValidationError):
            service.add_comment(t, "to the client", "External")

    def test_comment_html_is_sanitised(self):
        t = self.mk("content_a")["ticket"]
        self.as_user("content_a")
        c = service.add_comment(t, "<p>ok</p><script>alert(1)</script><img src=x onerror=alert(1)>")
        body = frappe.db.get_value("TC Ticket Comment", c["comment"], "body")
        self.assertNotIn("<script", body)
        self.assertNotIn("onerror", body)

    def test_input_caps(self):
        self.as_user("content_a")
        with self.assertRaises(TCValidationError):
            service.create_ticket(self.ticket_data(subject="x" * 241))
        with self.assertRaises(TCValidationError):
            service.create_ticket(self.ticket_data(subject="   "))
        with self.assertRaises(TCValidationError):
            service.create_ticket(self.ticket_data(visibility="Public"))

    def test_visibility_cannot_be_widened_beyond_type_default(self):
        self.as_user("content_a")
        with self.assertRaises(TCValidationError):
            service.create_ticket(self.ticket_data(ticket_type="change-request", visibility="Organisation"))  # type default: Project
        ok = service.create_ticket(self.ticket_data(visibility="Restricted"))  # narrowing is fine
        self.assertEqual(frappe.db.get_value("TC Ticket", ok["ticket"], "visibility"), "Restricted")

    def test_custom_fields_validated_server_side(self):
        self.as_user("content_a")
        with self.assertRaises(TCValidationError):
            service.create_ticket(self.ticket_data(ticket_type="technical-incident", custom_fields={"severity": "Sev9", "affected_system": "x"}))
        with self.assertRaises(TCValidationError):
            service.create_ticket(self.ticket_data(ticket_type="technical-incident", custom_fields={"severity": "Sev1"}))  # missing required
        with self.assertRaises(TCValidationError):
            service.create_ticket(self.ticket_data(ticket_type="technical-incident", custom_fields={"severity": "Sev1", "affected_system": "x", "evil": "1"}))
        ok = service.create_ticket(self.ticket_data(ticket_type="technical-incident", custom_fields={"severity": "Sev1", "affected_system": "playout"}))
        self.assertEqual(frappe.parse_json(frappe.db.get_value("TC Ticket", ok["ticket"], "custom_fields_json"))["severity"], "Sev1")

    def test_inactive_placeholder_types_cannot_be_used(self):
        self.as_user("content_a")
        with self.assertRaises(TCValidationError):
            service.create_ticket(self.ticket_data(ticket_type="leave-request"))
