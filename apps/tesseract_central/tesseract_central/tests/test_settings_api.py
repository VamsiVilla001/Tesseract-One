"""Settings screen API: who may use it, optimistic locking, validation, audit, priorities."""
import json

import frappe

from tesseract_central.api import settings as api
from tesseract_central.tests.base import TCTestCase
from tesseract_central.utils import config
from tesseract_central.utils.common import TCConflict, TCForbidden, TCValidationError


class TestSettingsApi(TCTestCase):
    def setUp(self):
        super().setUp()
        frappe.db.savepoint("tc_settings_api")

    def tearDown(self):
        frappe.set_user("Administrator")
        frappe.db.rollback(save_point="tc_settings_api")
        frappe.clear_document_cache("TC Settings", "TC Settings")
        super().tearDown()

    def stamp(self):
        return api.get()["modified"]

    def test_only_configurators_and_org_admins_can_use_it(self):
        for key in ("eng_a", "hod_eng_t", "ceo", "auditor", "client_a_admin", "slack_only"):
            self.as_user(key)
            with self.assertRaises(TCForbidden, msg=key):
                api.get()
            with self.assertRaises(TCForbidden, msg=key):
                api.update({"count_cap": 5}, "x")
            with self.assertRaises(TCForbidden, msg=key):
                api.save_priority("Sneaky", 1)
        for key in ("configurator", "orgadmin"):
            self.as_user(key)
            self.assertIn("settings", api.get())

    def test_get_returns_values_baseline_labels_and_safety_floor(self):
        self.as_user("configurator")
        d = api.get()
        self.assertEqual(d["settings"]["count_cap"], config.baseline()["settings"]["count_cap"])
        self.assertEqual(d["baseline"]["max_attachment_mb"], 10)
        self.assertIn("Largest upload", d["help"]["max_attachment_mb"])
        self.assertEqual(d["labels"]["count_cap"], "Count Cap")
        self.assertIn("exe", d["never_allowed_extensions"])
        self.assertEqual([p["priority_name"] for p in d["priorities"]], ["Low", "Medium", "High", "Critical"])

    def test_update_applies_audits_and_takes_effect(self):
        self.as_user("orgadmin")
        r = api.update({"count_cap": 321, "allowed_extensions": "pdf, txt"}, self.stamp())
        self.assertEqual(r["changed"], ["allowed_extensions", "count_cap"])
        self.assertEqual(config.get_int("count_cap"), 321)
        self.assertEqual(config.allowed_extensions(), {"pdf", "txt"})
        ev = frappe.get_all("TC Audit Event", {"action": "settings.update"}, ["before_json", "after_json", "actor_user"], order_by="creation desc", limit=1)[0]
        self.assertEqual(ev.actor_user, self.w.users["orgadmin"])
        self.assertIn("321", ev.after_json)
        self.assertIn("1000", ev.before_json)

    def test_stale_save_is_a_conflict(self):
        self.as_user("configurator")
        stale = self.stamp()
        api.update({"count_cap": 10}, stale)
        with self.assertRaises(TCConflict):
            api.update({"count_cap": 20}, stale)
        self.assertEqual(config.get_int("count_cap"), 10)

    def test_validation_errors_and_unknown_keys(self):
        self.as_user("configurator")
        for bad in ({"count_cap": -5}, {"allowed_extensions": "pdf, exe"}, {"import_profile_json": "{oops"}, {"default_page_size": 500, "max_page_size": 10}):
            with self.assertRaises(TCValidationError, msg=bad):
                api.update(bad, self.stamp())
        with self.assertRaises(TCValidationError):
            api.update({"password": "x"}, self.stamp())
        with self.assertRaises(TCValidationError):
            api.update({"rate_limits": [{"bucket": "", "max_requests": 5, "window_seconds": 60}]}, self.stamp())
        with self.assertRaises(TCValidationError):
            api.update({"rate_limits": [{"bucket": "x", "max_requests": 0, "window_seconds": 60}]}, self.stamp())
        with self.assertRaises(TCValidationError):  # duplicate bucket
            api.update({"rate_limits": [{"bucket": "x", "max_requests": 1, "window_seconds": 60}, {"bucket": "x", "max_requests": 2, "window_seconds": 60}]}, self.stamp())

    def test_rate_limit_table_and_import_profile_roundtrip(self):
        self.as_user("configurator")
        profile = json.loads(api.get()["settings"]["import_profile_json"])
        profile["truthy"].append("si")
        api.update({"rate_limits": [{"bucket": "export", "max_requests": 4, "window_seconds": 30}], "import_profile_json": json.dumps(profile)}, self.stamp())
        self.assertEqual(config.rate_limit("export"), (4, 30))
        self.assertIn("si", config.import_profile()["truthy"])

    def test_reset_restores_baseline(self):
        self.as_user("configurator")
        api.update({"count_cap": 7, "max_attachment_mb": 3}, self.stamp())
        api.reset(["count_cap"], self.stamp())
        self.assertEqual(config.get_int("count_cap"), 1000)
        self.assertEqual(config.get_int("max_attachment_mb"), 3)  # only the chosen key
        with self.assertRaises(TCValidationError):
            api.reset(["nope"], self.stamp())
        with self.assertRaises(TCValidationError):
            api.reset([], self.stamp())

    def test_priority_lifecycle(self):
        self.as_user("configurator")
        api.save_priority("Blocker", 50)
        self.assertEqual(frappe.db.get_value("TC Priority", "Blocker", "rank"), 50)
        api.save_priority("Blocker", 5, name="Blocker")  # reorder
        self.assertEqual(frappe.db.get_value("TC Priority", "Blocker", "rank"), 5)
        with self.assertRaises(TCValidationError):  # names are permanent
            api.save_priority("Renamed", 5, name="Blocker")
        with self.assertRaises(TCValidationError):
            api.save_priority("  ", 1)
        api.save_priority("Blocker", 5, is_default=1, name="Blocker")  # moves the default
        self.assertEqual(frappe.db.get_all("TC Priority", {"is_default": 1}, pluck="name"), ["Blocker"])
        with self.assertRaises(TCValidationError):  # cannot leave the system without an active default
            api.save_priority("Blocker", 5, is_active=0, is_default=0, name="Blocker")
        self.assertEqual(config.default_priority(), "Blocker")
        # a deactivated (non-default) priority can no longer be chosen on new tickets
        api.save_priority("Medium", 20, is_active=0, name="Medium")
        self.as_user("content_a")
        from tesseract_central.tc_ticketing import service

        with self.assertRaises(TCValidationError):
            service.create_ticket(self.ticket_data(priority="Medium"))
