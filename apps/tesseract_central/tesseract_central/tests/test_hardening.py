"""ADR-007 hardening: retention, cache invalidation, search paths, capped counts, 'mine' scope."""
import frappe

from tesseract_central.permissions import access
from tesseract_central.seed.synthetic import _insert, make_person
from tesseract_central.tc_admin import retention
from tesseract_central.tc_ticketing import queries, service
from tesseract_central.tests.base import TCTestCase


class TestHardening(TCTestCase):
    def test_retention_purges_only_expired_technical_rows(self):
        self.as_user("content_a")
        t = service.create_ticket(self.ticket_data(), request_key="keep-me")["ticket"]
        service.create_ticket(self.ticket_data(), request_key="expire-me")
        frappe.db.sql("update `tabTC Idempotency Record` set expires_at = date_sub(now(), interval 1 day) where idem_key like %s", "%expire-me")
        frappe.db.sql("update `tabTC Outbox Event` set state='Delivered', delivered_at = date_sub(now(), interval 90 day) where ticket=%s", t)
        events_before = frappe.db.count("TC Ticket Event", {"ticket": t})
        frappe.flags.in_test = True
        out = retention.purge()
        self.assertEqual(out["idempotency"], 1)
        self.assertGreaterEqual(out["outbox_delivered"], 1)
        self.assertTrue(frappe.db.exists("TC Idempotency Record", {"idem_key": ["like", "%keep-me"]}))
        self.assertEqual(frappe.db.count("TC Ticket Event", {"ticket": t}), events_before)  # business history untouched
        self.assertTrue(frappe.db.exists("TC Ticket", t))

    def test_new_idempotency_records_carry_an_expiry(self):
        self.as_user("content_a")
        service.create_ticket(self.ticket_data(), request_key="exp-check")
        self.assertIsNotNone(frappe.db.get_value("TC Idempotency Record", {"idem_key": ["like", "%exp-check"]}, "expires_at"))

    def test_person_scoped_change_invalidates_only_that_person(self):
        frappe.set_user("Administrator")
        make_person(self.w, "cache_a", "Cache A", orgs=["TESSERACT"])
        make_person(self.w, "cache_b", "Cache B", orgs=["TESSERACT"])
        ua, ub = self.w.users["cache_a"], self.w.users["cache_b"]
        access.invalidate()
        a1, b1 = access.get_context(ua), access.get_context(ub)
        _insert({"doctype": "TC Unit Membership", "person": self.w.people["cache_a"], "unit_scope": self.eng_scope, "state": "Active", "evidence": "x"})
        a2, b2 = access.get_context(ua), access.get_context(ub)
        self.assertIsNot(a1, a2)
        self.assertIn(self.eng_scope, a2.unit_scope_ids)  # fresh for the affected person
        self.assertEqual(b1, b2)  # other people untouched, still served from cache
        self.assertIsNotNone(access.cache().hget(access._CACHE_KEY, ub))

    def test_structural_change_invalidates_everyone(self):
        access.get_context(self.w.users["eng_a"])
        self.assertIsNotNone(access.cache().hget(access._CACHE_KEY, self.w.users["eng_a"]))
        _insert({"doctype": "TC Organisation", "org_code": "CACHE-ORG", "org_name": "Cache Org", "org_type": "Business Unit"})
        self.assertIsNone(access.cache().hget(access._CACHE_KEY, self.w.users["eng_a"]))

    def test_unreadable_cache_entry_is_treated_as_a_miss(self):
        user = self.w.users["eng_a"]
        access.cache().hset(access._CACHE_KEY, user, {"stale": "shape from an older release"})
        self.assertTrue(access.get_context(user).internal)

    def test_search_paths_stay_scoped(self):
        t = self.mk("content_a", subject="Quarterly playout rehearsal checklist")["ticket"]
        self.as_user("eng_a")
        find = lambda q: {r.name for r in queries.list_tickets({}, "all", q)["rows"]}  # noqa: E731
        # InnoDB FULLTEXT only sees committed rows, and unit tests run in one uncommitted transaction,
        # so the word-search path is verified on committed data by tests/benchmark.py::verify_search.
        self.assertIn(t, find(t))  # display key
        self.assertIn(t, find(t.lower()))
        self.assertIn(t, find("ch"))  # short-term LIKE fallback
        self.assertIsInstance(find("+playout* -rehearsal @@@"), set)  # operators are stripped to plain words, no SQL/FT injection
        self.as_user("outsider")
        for q in ("playout rehearsal", t, "ch"):
            self.assertNotIn(t, find(q))

    def test_count_is_capped_and_flagged(self):
        self.as_user("content_a")
        r = queries.list_tickets({}, "all")
        self.assertIn("total_capped", r)
        self.assertLessEqual(r["total"], 1000)
        self.assertFalse(r["total_capped"])

    def test_mine_scope_covers_owner_and_assignee_paths(self):
        owned, helping = self.mk("content_a")["ticket"], self.mk("content_a")["ticket"]
        self.as_user("hod_eng_t")
        service.assign(owned, self.person("eng_b"), self.version(owned))
        mine = lambda: {r.name for r in (self.as_user("eng_b"), queries.list_tickets({}, "mine"))[1]["rows"]}  # noqa: E731
        self.assertIn(owned, mine())  # owner-only fast path
        self.assertNotIn(helping, mine())
        self.as_user("hod_eng_t")
        service.assign(helping, self.person("eng_a"), self.version(helping), assignees=[self.person("eng_b")])
        both = mine()  # assignee path
        self.assertTrue({owned, helping} <= both)
        self.do("eng_b", owned, "decline", reason="no capacity")
        self.assertNotIn(owned, mine())

    def test_composite_indexes_exist(self):
        from tesseract_central.setup.install import COMPOSITE_INDEXES, OBSOLETE_INDEXES

        have = {(r[0], r[1]) for r in frappe.db.sql("select table_name, index_name from information_schema.statistics where table_schema = database()")}
        for doctype, _fields, name in COMPOSITE_INDEXES:
            self.assertIn((f"tab{doctype}", name), have, name)
        self.assertIn(("tabTC Ticket", "tc_ft_ticket_subject"), have)
        for doctype, name in OBSOLETE_INDEXES:
            self.assertNotIn((f"tab{doctype}", name), have, name)
