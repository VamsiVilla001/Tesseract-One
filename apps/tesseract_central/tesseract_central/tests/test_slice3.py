"""Slice 3: secure attachments, working calendars + SLA, escalations, client portal write flows."""
from datetime import datetime, timedelta

import frappe

from tesseract_central.api import portal
from tesseract_central.permissions import access
from tesseract_central.tc_ticketing import attachments, escalation, outbox, queries, service, sla
from tesseract_central.tc_workflows import business_time
from tesseract_central.tests.base import TCTestCase
from tesseract_central.utils.common import TCForbidden, TCInvalidTransition, TCNotFound, TCValidationError

PDF = b"%PDF-1.4 synthetic"
PNG = b"\x89PNG\r\n\x1a\n synthetic"
WEEK = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")


def make_calendar(code="std", tz="Asia/Kolkata", start="09:00:00", end="17:00:00", holidays=(), days=WEEK):
    d = frappe.get_doc(
        {"doctype": "TC Working Calendar", "calendar_code": code, "version": 1, "title": code, "status": "Draft", "timezone": tz,
         "intervals": [{"weekday": w, "start_time": start, "end_time": end} for w in days],
         "holidays": [{"holiday_date": h} for h in holidays]}
    ).insert(ignore_permissions=True)
    d.status = "Published"
    d.save(ignore_permissions=True)
    return d


def make_policy(code, calendar, **kw):
    d = frappe.get_doc({"doctype": "TC SLA Policy", "policy_code": code, "version": 1, "title": code, "status": "Draft", "calendar": calendar, **kw}).insert(ignore_permissions=True)
    d.status = "Published"
    d.save(ignore_permissions=True)
    return d


class TestBusinessTime(TCTestCase):
    """Pure functions: 09:00-17:00 IST Mon-Fri = 03:30-11:30 UTC."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cal = business_time.from_doc(make_calendar("bt", holidays=["2030-01-02"]))

    def test_within_one_day(self):
        self.assertEqual(business_time.add_minutes(self.cal, datetime(2030, 1, 1, 4, 0), 60), datetime(2030, 1, 1, 5, 0))  # Tue
        self.assertEqual(business_time.minutes_between(self.cal, datetime(2030, 1, 1, 4, 0), datetime(2030, 1, 1, 6, 30)), 150)

    def test_starts_outside_hours_and_rolls_over_night_holiday_and_weekend(self):
        # Tue 12:00 UTC is after close; Wed 2 Jan is a holiday -> clock starts Thu 03:30 UTC
        self.assertEqual(business_time.add_minutes(self.cal, datetime(2030, 1, 1, 12, 0), 30), datetime(2030, 1, 3, 4, 0))
        # Fri 4 Jan 11:00 UTC + 60 min: 30 min left on Friday, weekend skipped, 30 min on Monday
        self.assertEqual(business_time.add_minutes(self.cal, datetime(2030, 1, 4, 11, 0), 60), datetime(2030, 1, 7, 4, 0))
        self.assertEqual(business_time.minutes_between(self.cal, datetime(2030, 1, 4, 11, 0), datetime(2030, 1, 7, 4, 0)), 60)

    def test_inverse_property_and_zero_cases(self):
        start = datetime(2030, 1, 3, 2, 0)
        for minutes in (1, 45, 480, 481, 2400):
            due = business_time.add_minutes(self.cal, start, minutes)
            self.assertEqual(business_time.minutes_between(self.cal, start, due), minutes, minutes)
        self.assertEqual(business_time.minutes_between(self.cal, datetime(2030, 1, 5, 0, 0), datetime(2030, 1, 6, 23, 0)), 0)  # weekend
        self.assertEqual(business_time.minutes_between(self.cal, start, start - timedelta(hours=1)), 0)
        self.assertEqual(business_time.add_minutes(self.cal, start, 0), start)

    def test_daylight_saving_timezone(self):
        cal = business_time.from_doc(make_calendar("dst", tz="Europe/London"))
        # 09:00 London is 09:00 UTC in January but 08:00 UTC in July
        self.assertEqual(business_time.add_minutes(cal, datetime(2030, 1, 7, 0, 0), 1), datetime(2030, 1, 7, 9, 1))
        self.assertEqual(business_time.add_minutes(cal, datetime(2030, 7, 1, 0, 0), 1), datetime(2030, 7, 1, 8, 1))

    def test_calendar_validation_and_immutability(self):
        with self.assertRaises(TCValidationError):
            make_calendar("bad-tz", tz="Mars/Base")
        with self.assertRaises(TCValidationError):
            make_calendar("bad-hours", start="18:00:00", end="09:00:00")
        with self.assertRaises(TCValidationError):
            frappe.get_doc({"doctype": "TC Working Calendar", "calendar_code": "overlap", "version": 1, "title": "x", "timezone": "UTC",
                            "intervals": [{"weekday": "Monday", "start_time": "09:00:00", "end_time": "12:00:00"},
                                          {"weekday": "Monday", "start_time": "11:00:00", "end_time": "13:00:00"}]}).insert(ignore_permissions=True)
        published = frappe.get_doc("TC Working Calendar", "bt-v1")
        published.title = "changed"
        with self.assertRaises(TCValidationError):
            published.save(ignore_permissions=True)


class TestSLA(TCTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # 24x7 calendar so tests do not depend on the wall clock
        cls.cal = make_calendar("always", tz="UTC", start="00:00:00", end="23:59:00", days=WEEK + ("Saturday", "Sunday"))
        cls.make_type("sla-task")
        cls.pol = make_policy("sla-task", cls.cal.name, ticket_type="sla-task", first_response_minutes=30, resolution_minutes=240, pause_groups="Blocked,On Hold")
        make_policy("sla-task-critical", cls.cal.name, ticket_type="sla-task", priority="Critical", resolution_minutes=60)

    def inst(self, ticket, metric="Resolution", segment=None):
        f = {"ticket": ticket, "metric": metric}
        if segment:
            f["lifecycle_segment"] = segment
        return frappe.db.get_value("TC Ticket SLA Instance", f, "*", as_dict=True)

    def test_no_policy_means_no_sla_and_no_invented_default(self):
        t = self.mk("content_a")["ticket"]  # plain 'task' has no policy configured
        self.assertIsNone(frappe.db.get_value("TC Ticket", t, "sla_policy"))
        self.assertEqual(sla.for_ticket(t), [])

    def test_policy_and_calendar_are_pinned_and_most_specific_wins(self):
        t = self.mk("content_a", ticket_type="sla-task")["ticket"]
        row = frappe.db.get_value("TC Ticket", t, ["sla_policy", "calendar"], as_dict=True)
        self.assertEqual((row.sla_policy, row.calendar), (self.pol.name, self.cal.name))
        r = self.inst(t)
        self.assertEqual((r.state, r.target_minutes), ("Running", 240))
        self.assertIsNotNone(r.due_at)
        crit = self.mk("content_a", ticket_type="sla-task", priority="Critical")["ticket"]
        self.assertEqual(frappe.db.get_value("TC Ticket", crit, "sla_policy"), "sla-task-critical-v1")
        self.assertEqual(self.inst(crit).target_minutes, 60)
        self.assertIsNone(self.inst(crit, "First Response"))  # that policy sets no first-response target

    def test_first_response_met_on_acceptance(self):
        t = self.mk("content_a", ticket_type="sla-task")["ticket"]
        self.assertEqual(self.inst(t, "First Response").state, "Running")
        self.assign_and_accept(t)
        self.assertEqual(self.inst(t, "First Response").state, "Met")

    def test_pause_and_resume_keep_the_remaining_budget(self):
        t = self.mk("content_a", ticket_type="sla-task")["ticket"]
        self.assign_and_accept(t)
        self.do("eng_a", t, "block", reason="waiting for client assets")
        p = self.inst(t)
        self.assertEqual((p.state, p.due_at, p.pause_reason), ("Paused", None, "waiting for client assets"))
        # simulate 3 hours spent blocked: must not consume the budget
        frappe.db.set_value("TC Ticket SLA Instance", p.name, "consumed_minutes", 40)
        self.do("eng_a", t, "unblock")
        r = self.inst(t)
        self.assertEqual(r.state, "Running")
        left = business_time.minutes_between(sla.calendar(self.cal.name), r.running_since, r.due_at)
        self.assertEqual(left, 200)  # 240 target - 40 consumed

    def test_resolution_met_and_reopen_starts_a_new_clock(self):
        t = self.mk("content_a", ticket_type="sla-task")["ticket"]
        self.resolve(t)
        self.assertEqual(self.inst(t, segment=1).state, "Met")
        self.do("content_a", t, "reopen", reason="regression")
        second = self.inst(t, segment=2)
        self.assertEqual((second.state, second.lifecycle_segment), ("Running", 2))
        self.assertEqual(self.inst(t, segment=1).state, "Met")  # history kept

    def test_cancel_voids_clocks(self):
        t = self.mk("content_a", ticket_type="sla-task")["ticket"]
        self.do("content_a", t, "cancel", reason="not needed")
        self.assertEqual(self.inst(t).state, "Cancelled")

    def test_breach_sweep_is_idempotent_and_recorded(self):
        t = self.mk("content_a", ticket_type="sla-task")["ticket"]
        r = self.inst(t)
        future = frappe.utils.now_datetime() + timedelta(days=2)
        self.assertEqual(sla.sweep(), 0)  # nothing overdue yet
        self.assertGreaterEqual(sla.sweep(now=future), 1)
        b = self.inst(t)
        self.assertEqual((b.state, b.breached_at), ("Breached", r.due_at))
        n = frappe.db.count("TC Ticket Event", {"ticket": t, "event_type": "sla_breached"})
        sla.sweep(now=future)
        self.assertEqual(frappe.db.count("TC Ticket Event", {"ticket": t, "event_type": "sla_breached"}), n)
        # resolving later does not turn a breach into "met"
        self.resolve(t)
        self.assertEqual(self.inst(t).state, "Breached")

    def test_deadline_is_independent_of_sla(self):
        t = self.mk("content_a", ticket_type="sla-task", current_due_at="2031-01-01 10:00:00")["ticket"]
        self.assertNotEqual(str(self.inst(t).due_at), "2031-01-01 10:00:00")

    def test_policy_validation_and_config_permissions(self):
        with self.assertRaises(TCValidationError):
            make_policy("no-target", self.cal.name)
        with self.assertRaises(TCValidationError):
            make_policy("bad-pause", self.cal.name, resolution_minutes=10, pause_groups="Lunch")
        self.assertFalse(frappe.has_permission("TC SLA Policy", "write", user=self.w.users["hod_eng_t"]))
        self.assertTrue(frappe.has_permission("TC SLA Policy", "write", user=self.w.users["configurator"]))

    def test_sla_shown_in_ticket_detail(self):
        t = self.mk("content_a", ticket_type="sla-task")["ticket"]
        d = self.get("content_a", t)
        self.assertEqual({s["metric"] for s in d["sla"]}, {"First Response", "Resolution"})


class TestEscalation(TCTestCase):
    def policy(self, code, trigger, recipient, **kw):
        d = frappe.get_doc({"doctype": "TC Escalation Policy", "policy_code": code, "version": 1, "title": code, "status": "Draft",
                            "trigger": trigger, "recipient_kind": recipient, **kw}).insert(ignore_permissions=True)
        d.status = "Published"
        d.save(ignore_permissions=True)
        return d

    def events_for(self, ticket, policy=None):
        f = {"ticket": ticket}
        if policy:
            f["policy"] = policy.name
        return frappe.get_all("TC Escalation Event", f, ["recipient", "delivery_state", "trigger", "detail"])

    def test_overdue_follows_real_reporting_line_not_department_or_ceo(self):
        pol = self.policy("overdue-mgr", "Overdue", "Owner's Manager", threshold_minutes=0)
        t = self.mk("content_a", current_due_at="2020-01-01 10:00:00")["ticket"]
        self.assign_and_accept(t)  # owner eng_a reports to 'mgr' (not the Engineering HOD, not the CEO)
        frappe.set_user("Administrator")
        escalation.sweep()
        ev = self.events_for(t, pol)
        self.assertEqual([e.recipient for e in ev], [self.person("mgr")])
        self.assertEqual(ev[0].delivery_state, "Queued")
        self.assertEqual(frappe.db.get_value("TC Ticket", t, "accountable_owner"), self.person("eng_a"))  # never reassigns

    def test_duplicates_are_suppressed_and_notification_is_delivered_once(self):
        self.policy("overdue-owner", "Overdue", "Accountable Owner")
        t = self.mk("content_a", current_due_at="2020-01-01 10:00:00")["ticket"]
        self.assign_and_accept(t)
        frappe.set_user("Administrator")
        escalation.sweep()
        escalation.sweep()
        mine = [e for e in self.events_for(t) if e.recipient == self.person("eng_a")]
        self.assertEqual(len(mine), 1)
        outbox.process_outbox()
        outbox.process_outbox()
        logs = frappe.get_all("Notification Log", {"document_name": t, "for_user": self.w.users["eng_a"], "subject": ["like", "Escalation%"]})
        self.assertEqual(len(logs), 1)

    def test_restricted_case_does_not_escalate_into_management(self):
        self.policy("overdue-head", "Overdue", "Unit Head")
        t = self.mk("content_a", visibility="Restricted", current_due_at="2020-01-01 10:00:00")["ticket"]
        frappe.set_user("Administrator")
        escalation.sweep()
        ev = [e for e in self.events_for(t) if e.recipient == self.person("hod_eng_t")]
        self.assertEqual(ev[0].delivery_state, "Suppressed (no access)")
        outbox.process_outbox()
        self.assertFalse(frappe.db.exists("Notification Log", {"document_name": t, "for_user": self.w.users["hod_eng_t"]}))

    def test_unresolvable_recipient_is_recorded_not_silently_rerouted(self):
        self.policy("overdue-pm", "Overdue", "Project Manager")
        t = self.mk("content_a", current_due_at="2020-01-01 10:00:00")["ticket"]  # no project
        frappe.set_user("Administrator")
        escalation.sweep()
        ev = [e for e in self.events_for(t) if e.trigger == "Overdue" and not e.recipient]
        self.assertTrue(ev and "No recipient" in ev[0].detail)

    def test_unacknowledged_assignment_and_threshold(self):
        self.policy("unack", "Unacknowledged Assignment", "Unit Head", threshold_minutes=60)
        t = self.mk("content_a")["ticket"]
        self.as_user("hod_eng_t")
        service.assign(t, self.person("eng_a"), self.version(t))
        frappe.set_user("Administrator")
        escalation.sweep()
        self.assertFalse([e for e in self.events_for(t) if e.trigger == "Unacknowledged Assignment"])  # threshold not reached
        escalation.sweep(now=frappe.utils.now_datetime() + timedelta(hours=2))
        self.assertEqual([e.recipient for e in self.events_for(t) if e.trigger == "Unacknowledged Assignment"], [self.person("hod_eng_t")])

    def test_resolved_tickets_do_not_escalate(self):
        t = self.mk("content_a", current_due_at="2020-01-01 10:00:00")["ticket"]
        self.resolve(t)
        pol = self.policy("overdue-owner2", "Overdue", "Accountable Owner")  # published after the work was delivered
        frappe.set_user("Administrator")
        escalation.sweep()
        self.assertEqual(self.events_for(t, pol), [])


class TestAttachments(TCTestCase):
    def test_upload_versioning_and_history(self):
        t = self.mk("content_a")["ticket"]
        self.as_user("content_a")
        v1 = attachments.add(t, "brief.png", PNG)
        v2 = attachments.add(t, "brief.png", PNG + b" v2", supersedes=v1["attachment"])
        self.assertEqual(v2["version_no"], 2)
        rows = {r.name: r for r in attachments.listing(t)}
        self.assertEqual((rows[v1["attachment"]].is_current, rows[v2["attachment"]].is_current), (0, 1))
        self.assertEqual(attachments.read(v1["attachment"])[1], PNG)  # old version is kept, not overwritten
        with self.assertRaises(TCValidationError):
            attachments.add(t, "brief.png", PNG, supersedes=v1["attachment"])  # only the current version can be superseded
        with self.assertRaises(TCValidationError):
            attachments.add(t, "corrupt.pdf", PDF)  # looks like a PDF but cannot be read: clean validation error
        self.assertIn("attachment_added", [e["event_type"] for e in queries.get_ticket(t)["events"]])

    def test_type_size_and_content_rules(self):
        t = self.mk("content_a")["ticket"]
        self.as_user("content_a")
        for name, content in (("run.exe", b"MZ\x90"), ("page.html", b"<script>"), ("pic.svg", b"<svg>"), ("fake.pdf", b"MZ\x90 not a pdf"),
                              ("fake.png", b"not a png"), ("empty.txt", b""), ("noext", b"x"), ("../../etc/passwd", b"x")):
            with self.assertRaises(TCValidationError, msg=name):
                attachments.add(t, name, content)
        with self.assertRaises(TCValidationError):
            attachments.add(t, "big.txt", b"a" * (attachments.max_bytes() + 1))
        ok = attachments.add(t, "..\\..\\evil name?.png", PNG)
        self.assertEqual(frappe.db.get_value("TC Ticket Attachment", ok["attachment"], "file_name"), "evil name_.png")

    def test_only_participants_can_attach_and_only_viewers_can_download(self):
        t = self.mk("content_a", visibility="Participants")["ticket"]
        self.as_user("content_a")
        a = attachments.add(t, "notes.txt", b"internal notes")["attachment"]
        self.as_user("eng_b")
        with self.assertRaises(TCNotFound):
            attachments.read(a)
        with self.assertRaises(TCNotFound):
            attachments.add(t, "x.txt", b"x")
        self.as_user("hod_eng_t")  # manager scope: may read
        self.assertEqual(attachments.read(a)[1], b"internal notes")
        with self.assertRaises(TCNotFound):
            attachments.read("TCF-99999999")

    def test_raw_file_is_private_and_follows_ticket_scope(self):
        t = self.mk("content_a", visibility="Participants")["ticket"]
        self.as_user("content_a")
        a = attachments.add(t, "notes.txt", b"secret")["attachment"]
        f = frappe.get_doc("File", frappe.db.get_value("TC Ticket Attachment", a, "file"))
        self.assertEqual((f.is_private, f.owner), (1, "Administrator"))
        self.assertTrue(f.file_url.startswith("/private/"))
        self.assertFalse(frappe.has_permission("File", "read", doc=f, user=self.w.users["outsider"]))
        self.assertFalse(frappe.has_permission("File", "read", doc=f, user=self.w.users["client_a_admin"]))
        self.assertFalse(frappe.has_permission("TC Ticket Attachment", "read", doc=frappe.get_doc("TC Ticket Attachment", a), user=self.w.users["eng_b"]))

    def test_uploader_loses_access_when_excluded(self):
        t = self.mk("content_a", ticket_type="task")["ticket"]
        self.as_user("hod_eng_t")
        service.add_participant(t, self.person("eng_b"), "Contributor", None, self.version(t))
        self.as_user("eng_b")
        a = attachments.add(t, "mine.txt", b"x")["attachment"]
        self.as_user("hod_eng_t")
        service.remove_participant(t, self.person("eng_b"), "Contributor", self.version(t))
        service.add_participant(t, self.person("eng_b"), "Excluded (Conflict)", "conflict", self.version(t))
        self.as_user("eng_b")
        with self.assertRaises(TCNotFound):
            attachments.read(a)
        f = frappe.get_doc("File", frappe.db.get_value("TC Ticket Attachment", a, "file"))
        self.assertFalse(frappe.has_permission("File", "read", doc=f, user=self.w.users["eng_b"]))

    def test_closed_ticket_rejects_uploads(self):
        t = self.mk("content_a")["ticket"]
        self.do("content_a", t, "cancel", reason="x")
        self.as_user("content_a")
        with self.assertRaises(TCInvalidTransition):
            attachments.add(t, "late.txt", b"x")


class TestPortalWrite(TCTestCase):
    def as_client(self, key):
        frappe.set_user(self.w.users[key])
        access.invalidate()

    def new_request(self, key="client_a_user", project="PRJ-A1", **over):
        self.as_client(key)
        data = {"ticket_type": "client-service-request", "subject": "Need lower-third update", "project": self.w.projects[project], **over}
        return service.client_create_ticket(data)["ticket"]

    def test_client_can_raise_a_request_only_inside_their_project_scope(self):
        t = self.new_request()
        row = frappe.db.get_value("TC Ticket", t, ["status", "requester", "source_channel", "client_visible", "responsible_org", "external_organisation"], as_dict=True)
        self.assertEqual((row.status, row.source_channel, row.client_visible), ("open", "Portal", 1))
        self.assertEqual(row.requester, self.w.people["client_a_user"])
        self.assertEqual(row.external_organisation, self.w.clients["CLIENT-A"])
        for bad in ("PRJ-A2", "PRJ-B1"):  # out of project scope / another client
            with self.assertRaises(TCForbidden):
                self.new_request(project=bad)
        with self.assertRaises(TCValidationError):  # internal-only type
            self.new_request(ticket_type="task")
        with self.assertRaises(TCValidationError):
            self.new_request(subject="  ")

    def test_client_payload_cannot_set_internal_fields(self):
        t = self.new_request(visibility="Organisation", priority="Critical", responsible_org=self.w.orgs["IXG"], accountable_owner=self.w.people["ceo"], client_visible=0)
        row = frappe.db.get_value("TC Ticket", t, ["visibility", "priority", "responsible_org", "accountable_owner"], as_dict=True)
        self.assertEqual((row.visibility, row.priority, row.responsible_org, row.accountable_owner), ("Project", "Medium", self.S, None))

    def test_request_is_visible_to_staff_with_scope_and_to_scoped_client_colleagues_only(self):
        t = self.new_request()
        self.assertTrue(self.visible_to("pm", t))  # PM of PRJ-A1
        self.assertFalse(self.visible_to("eng_a", t))
        self.as_client("client_a_admin")
        self.assertIn(t, {r["name"] for r in portal.list_tickets()["rows"]})
        self.as_client("client_b_user")
        with self.assertRaises(TCNotFound):
            portal.get(t)

    def test_client_comment_is_external_and_idempotent_and_scoped(self):
        t = self.new_request()
        self.as_client("client_a_user")
        c1 = service.client_add_comment(t, "<b>please</b><script>x</script>", "k1")
        c2 = service.client_add_comment(t, "<b>please</b><script>x</script>", "k1")
        self.assertEqual(c1, c2)
        row = frappe.db.get_value("TC Ticket Comment", c1["comment"], ["visibility", "body"], as_dict=True)
        self.assertEqual(row.visibility, "External")
        self.assertNotIn("<script", row.body)
        self.as_client("client_b_user")
        with self.assertRaises(TCNotFound):
            service.client_add_comment(t, "hi")
        self.as_user("pm")
        with self.assertRaises(TCForbidden):  # staff cannot use the client path
            service.client_add_comment(t, "hi")

    def test_client_review_approval_flow(self):
        t = self.new_request()
        self.as_user("pm")
        service.assign(t, self.person("content_a"), self.version(t), reason="design work")
        self.do("content_a", t, "accept")
        self.as_user("pm")
        service.add_participant(t, self.w.people["client_a_user"], "Client Reviewer", None, self.version(t))
        with self.assertRaises(TCValidationError):  # another client's member cannot review
            service.add_participant(t, self.w.people["client_b_user"], "Client Reviewer", None, self.version(t))
        self.do("content_a", t, "submit_review", evidence="v1 delivered")
        self.as_client("client_a_user")
        d = portal.get(t)
        self.assertTrue(d["pending_decision"])
        with self.assertRaises(TCForbidden):  # only review decisions are exposed
            service.client_decide(t, "cancel", d["version"], "x")
        with self.assertRaises(TCValidationError):
            service.client_decide(t, "request_rework", d["version"])  # reason required
        service.client_decide(t, "request_rework", d["version"], "logo is wrong")
        self.assertEqual(self.status(t), "in_progress")
        self.do("content_a", t, "submit_review", evidence="v2 delivered")
        self.as_client("client_a_user")
        service.client_decide(t, "approve", self.version(t))
        self.assertEqual(self.status(t), "resolved")
        self.as_client("client_a_admin")  # no pending approval of their own
        with self.assertRaises((TCForbidden, TCInvalidTransition)):
            service.client_decide(t, "approve", self.version(t))

    def test_external_files_reach_clients_internal_files_never(self):
        t = self.new_request()
        self.as_user("pm")
        internal = attachments.add(t, "costing.txt", b"margin 40%")["attachment"]
        external = attachments.add(t, "preview.png", PNG, "External")["attachment"]
        self.as_client("client_a_user")
        listed = [a["name"] for a in portal.get(t)["attachments"]]
        self.assertEqual(listed, [external])
        self.assertEqual(attachments.read(external, client=True)[1], PNG)
        with self.assertRaises(TCNotFound):
            attachments.read(internal, client=True)
        self.as_client("client_b_user")
        with self.assertRaises(TCNotFound):
            attachments.read(external, client=True)
        # retracting publication removes access to the file as well
        self.as_user("pm")
        service.set_client_visibility(t, False, "retract", self.version(t))
        self.as_client("client_a_admin")
        with self.assertRaises(TCNotFound):
            attachments.read(external, client=True)

    def test_portal_meta_lists_only_scoped_projects_and_portal_types(self):
        self.as_client("client_a_user")
        m = portal.meta()
        self.assertEqual([p["name"] for p in m["projects"]], [self.w.projects["PRJ-A1"]])
        self.assertTrue(all(t["name"] != "task" for t in m["types"]))

    def test_client_is_notified_about_their_ticket_but_never_internal_comments(self):
        t = self.new_request()
        self.as_user("pm")
        service.add_comment(t, "internal chatter", "Internal")
        service.add_comment(t, "Hello, we are on it", "External")
        outbox.process_outbox()
        subjects = [r.subject for r in frappe.get_all("Notification Log", {"document_name": t, "for_user": self.w.users["client_a_user"]}, ["subject"])]
        self.assertEqual(len([s for s in subjects if "comment" in s.lower()]), 1)
