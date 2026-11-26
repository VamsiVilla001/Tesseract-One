"""Operational limits and lists are configuration (TC Settings / TC Priority), not code."""
import io
import json

import frappe
import openpyxl

from tesseract_central.tc_admin import imports
from tesseract_central.tc_ticketing import attachments, queries, service
from tesseract_central.tests.base import TCTestCase
from tesseract_central.utils import config
from tesseract_central.utils.common import TCValidationError


class TestConfiguration(TCTestCase):
    def setUp(self):
        super().setUp()
        frappe.db.savepoint("tc_cfg_test")

    def tearDown(self):
        frappe.set_user("Administrator")
        frappe.db.rollback(save_point="tc_cfg_test")
        frappe.clear_document_cache("TC Settings", "TC Settings")
        super().tearDown()

    def settings(self, **values):
        frappe.set_user("Administrator")
        doc = frappe.get_doc("TC Settings")
        doc.update(values)
        doc.save()
        return doc

    def test_baseline_is_copied_into_the_editable_record_on_install(self):
        doc = frappe.get_doc("TC Settings")
        base = config.baseline()
        self.assertEqual(doc.count_cap, base["settings"]["count_cap"])
        self.assertEqual({r.bucket for r in doc.rate_limits}, {r["bucket"] for r in base["rate_limits"]})
        self.assertEqual(json.loads(doc.import_profile_json)["sheets"], base["import_profile"]["sheets"])

    def test_allowed_file_types_and_size_follow_settings(self):
        t = self.mk("content_a")["ticket"]
        self.as_user("content_a")
        with self.assertRaises(TCValidationError):
            attachments.add(t, "clip.wav", b"RIFF synthetic")
        self.settings(allowed_extensions="txt, wav", max_attachment_mb=1)
        self.as_user("content_a")
        self.assertTrue(attachments.add(t, "clip.wav", b"RIFF synthetic")["attachment"])
        with self.assertRaises(TCValidationError):
            attachments.add(t, "pic.png", b"\x89PNG\r\n\x1a\n")  # no longer allowed
        with self.assertRaises(TCValidationError):
            attachments.add(t, "big.txt", b"a" * (1024 * 1024 + 1))

    def test_dangerous_types_can_never_be_configured_in(self):
        for ext in ("exe", "html", "svg", "js"):
            with self.assertRaises(TCValidationError, msg=ext):
                self.settings(allowed_extensions=f"txt, {ext}")

    def test_priorities_are_data(self):
        frappe.set_user("Administrator")
        frappe.get_doc({"doctype": "TC Priority", "priority_name": "Showstopper", "rank": 99, "is_active": 1}).insert()
        urgent = self.mk("content_a", priority="Showstopper", subject="cfg prio top")["ticket"]
        normal = self.mk("content_a", priority="Low", subject="cfg prio low")["ticket"]
        self.as_user("content_a")
        order = [r.name for r in queries.list_tickets({}, "created", None, "priority desc", 1, 100)["rows"] if r.name in (urgent, normal)]
        self.assertEqual(order, [urgent, normal])  # sorted by configured rank
        with self.assertRaises(TCValidationError):
            service.create_ticket(self.ticket_data(priority="Whenever"))
        frappe.set_user("Administrator")
        frappe.db.set_value("TC Priority", "Showstopper", "is_active", 0)
        self.as_user("content_a")
        with self.assertRaises(TCValidationError):
            service.create_ticket(self.ticket_data(priority="Showstopper"))

    def test_only_one_default_priority(self):
        frappe.set_user("Administrator")
        with self.assertRaises(TCValidationError):
            frappe.get_doc({"doctype": "TC Priority", "priority_name": "Second default", "rank": 1, "is_active": 1, "is_default": 1}).insert()
        self.assertEqual(config.default_priority(), "Medium")

    def test_count_cap_and_page_sizes_follow_settings(self):
        for i in range(4):
            self.mk("content_a", subject=f"cfg cap {i}")
        self.settings(count_cap=2, default_page_size=3, max_page_size=3)
        self.as_user("content_a")
        r = queries.list_tickets({}, "created", None, "modified desc", 1, 50)
        self.assertEqual((r["total"], r["total_capped"], r["limit"], len(r["rows"])), (2, True, 3, 3))

    def test_input_caps_follow_settings(self):
        self.settings(max_body_chars=10, max_reason_chars=5)
        t = self.mk("content_a")["ticket"]
        self.as_user("content_a")
        with self.assertRaises(TCValidationError):
            service.add_comment(t, "this comment is longer than ten characters")
        with self.assertRaises(TCValidationError):
            service.transition(t, "cancel", self.version(t), reason="too long a reason")

    def test_rate_limits_come_from_the_settings_table(self):
        self.assertEqual(config.rate_limit("export"), (10, 60))
        doc = frappe.get_doc("TC Settings")
        next(r for r in doc.rate_limits if r.bucket == "export").max_requests = 3
        doc.default_rate_limit = 77
        doc.save()
        self.assertEqual(config.rate_limit("export"), (3, 60))
        self.assertEqual(config.rate_limit("a-new-bucket")[0], 77)

    def test_import_profile_is_configurable(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "People"
        ws.append(["Display name", "Chat handle", "Status", "Team A"])
        ws.append(["Alpha", "@alpha", "ok", "si"])
        buf = io.BytesIO()
        wb.save(buf)
        with self.assertRaises(TCValidationError):  # not understood by the shipped profile
            imports.parse_workbook(buf.getvalue())
        profile = {"sheets": ["People"], "name_columns": ["Display name"], "handle_columns": ["Chat handle"],
                   "base_columns": ["display name", "chat handle", "status"], "match_status": {}, "truthy": ["si"]}
        self.settings(import_profile_json=json.dumps(profile))
        parsed = imports.parse_workbook(buf.getvalue())
        self.assertEqual((parsed["sheet"], parsed["flag_columns"]), ("People", ["Team A"]))
        self.assertEqual(imports.analyse(parsed)["participation_by_channel"], {"Team A": 1})

    def test_settings_validation_and_permissions(self):
        with self.assertRaises(TCValidationError):
            self.settings(count_cap=-1)
        with self.assertRaises(TCValidationError):
            self.settings(import_profile_json="{not json")
        with self.assertRaises(TCValidationError):
            self.settings(default_page_size=500, max_page_size=100)
        self.assertFalse(frappe.has_permission("TC Settings", "write", user=self.w.users["eng_a"]))
        self.assertFalse(frappe.has_permission("TC Settings", "read", user=self.w.users["eng_a"]))
        self.assertTrue(frappe.has_permission("TC Settings", "write", user=self.w.users["configurator"]))

    def test_portal_decisions_follow_the_workflow_effect_not_an_action_name(self):
        from tesseract_central.tc_workflows import engine

        wf = engine.load("tc-standard-v1")
        effects = {t.action_key: t.effect for t in wf.transitions}
        allowed = {k for k, e in effects.items() if e in service.CLIENT_EFFECTS}
        self.assertEqual(allowed, {"approve", "request_rework"})  # derived from data in the baseline workflow
