"""Workbook import: stage -> preview -> confirm. Uses SYNTHETIC workbooks only (never the real files)."""
import io

import frappe
import openpyxl

from tesseract_central.permissions import access
from tesseract_central.tc_admin import imports
from tesseract_central.tests.base import TCTestCase
from tesseract_central.utils.common import TCForbidden, TCValidationError

HEADERS = [
    "Slack name", "Slack handle", "Roster name (suggested match)", "Department", "Region", "Match status", "Observed membership",
    "Tesseract org-int", "Tesseract India", "SKWAD BGMI", "SKWAD support", "SKWAD AI", "IXG wall/CCV", "IXG multi-audio",
    "Primary company (confirm)", "Notes",
]
Y = "Yes"
ROWS = [
    # name, handle, roster, dept, region, match, observed, flags(7)
    ("a1", "@a.one", "Alpha One", "Engineering", "India", "Suggested match", "Tesseract", [Y, Y, None, None, None, None, None]),
    ("b2", "@b.two", "Beta Two", "Content", "India", "Suggested match", "Tesseract + SKWAD", [Y, Y, Y, None, None, None, None]),
    ("c3", "@c.three", "Gamma Three", "Projects", "India", "Suggested match", "Tesseract + IXG", [Y, Y, None, None, None, None, Y]),
    ("d4", "@d.four", "Delta Four", "Live Production", "Indonesia", "Suggested match", "Tesseract + SKWAD + IXG", [Y, Y, Y, Y, Y, None, Y]),
    ("e5", "@e.five", "Same Name", "Engineering", "India", "Suggested match", "Tesseract", [Y, None, None, None, None, None, None]),
    ("e6", "@e.six", "Same  Name", "Content", "India", "Suggested match", "Tesseract", [Y, None, None, None, None, None, None]),
    ("f7", "@f.seven", "Review Me", "Operations", "India", "Needs identity review", "Tesseract", [Y, None, None, None, None, None, None]),
    ("g8", "@g.eight", None, None, None, "No clear roster match", "Tesseract", [Y, None, None, None, None, None, None]),
    ("h9", "@h.nine", None, None, None, "No clear roster match", "Tesseract + SKWAD", [Y, None, Y, None, None, None, None]),
    ("i10", "@i.ten", "Wrongly Declared", "QA", "India", "Suggested match", "Tesseract", [Y, None, Y, None, None, None, None]),  # declared != flags
]


def workbook_bytes(rows=ROWS, extra_summary_sheet=True, headers=HEADERS):
    wb = openpyxl.Workbook()
    if extra_summary_sheet:
        s = wb.active
        s.title = "Membership Summary"
        s.append(["Observed membership", "Slack accounts"])
    ws = wb.create_sheet("Account Mapping") if extra_summary_sheet else wb.active
    if not extra_summary_sheet:
        ws.title = "Account Mapping"
    ws.append(headers)
    for name, handle, roster, dept, region, match, observed, flags in rows:
        ws.append([name, handle, roster, dept, region, match, observed, *flags, None, None])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


CHANNEL_MAP = {"Tesseract org-int": "TESSERACT", "SKWAD BGMI": "SKWAD", "IXG multi-audio": "IXG"}


class TestImport(TCTestCase):
    def setUp(self):
        super().setUp()
        frappe.db.savepoint("tc_import_test")  # imports mutate shared tables: isolate each test
        self.as_user("orgadmin")

    def tearDown(self):
        frappe.set_user("Administrator")
        frappe.db.rollback(save_point="tc_import_test")
        access.invalidate()
        super().tearDown()

    def stage(self, data=None):
        return imports.stage_workbook(data or workbook_bytes(), "synthetic.xlsx")

    def test_preview_totals_reconcile_with_the_source(self):
        r = self.stage()
        s = r["summary"]
        self.assertEqual(s["total_accounts"], len(ROWS))
        self.assertEqual(sum(s["observed_membership"].values()), len(ROWS))
        self.assertEqual(s["observed_membership"]["Tesseract"], 5)
        self.assertEqual(s["observed_membership"]["Tesseract + SKWAD"], 3)  # includes the 'Wrongly Declared' row by flags
        self.assertEqual(s["observed_membership"]["Tesseract + IXG"], 1)
        self.assertEqual(s["observed_membership"]["Tesseract + SKWAD + IXG"], 1)
        self.assertEqual(s["match_status"], {"Suggested Match": 7, "Needs Identity Review": 1, "No Clear Match": 2})
        self.assertEqual(s["participation_by_group"], {"Tesseract": 10, "SKWAD": 4, "IXG": 2})
        self.assertEqual(s["primary_company_filled"], 0)  # never inferred
        self.assertEqual(s["duplicate_name_candidates"], ["same name"])  # whitespace/case normalised for matching only
        self.assertEqual([m["row"] for m in s["membership_column_mismatches"]], [11])  # spreadsheet row of the wrongly declared account
        self.assertEqual(frappe.db.count("TC Import Row", {"batch": r["batch"]}), len(ROWS))

    def test_raw_values_checksum_and_source_row_are_retained(self):
        r = self.stage()
        row = frappe.get_all("TC Import Row", {"batch": r["batch"], "row_no": 2}, ["raw_json", "row_checksum", "display_name"])[0]
        self.assertIn("@a.one", row.raw_json)
        self.assertEqual(len(row.row_checksum), 64)
        self.assertEqual(len(frappe.db.get_value("TC Import Batch", r["batch"], "checksum")), 64)

    def test_duplicates_and_unresolved_rows_are_quarantined_not_created(self):
        r = self.stage()
        plan = r["plan"]
        self.assertEqual(plan["would_create_people"], 5)  # 7 suggested minus 2 same-name duplicates
        self.assertEqual(plan["quarantined_rows"], 5)  # 2 duplicates + 1 review + 2 unmatched
        before = frappe.db.count("TC Person")
        c = imports.confirm(r["batch"], CHANNEL_MAP)
        self.assertEqual(c["people_created"], 5)
        self.assertEqual(frappe.db.count("TC Person"), before + 5)
        names = set(frappe.db.get_all("TC Person", pluck="full_name"))
        self.assertNotIn("Review Me", names)
        self.assertEqual(frappe.db.count("TC Person", {"full_name": ["like", "Same%Name"]}), 0)  # same name never merged or auto-created

    def test_confirm_creates_unverified_people_and_proposed_memberships_only(self):
        r = self.stage()
        imports.confirm(r["batch"], CHANNEL_MAP)
        person = frappe.get_doc("TC Person", {"slack_handle": "d.four"})
        self.assertEqual((person.status, person.identity_state, person.user), ("Pending Verification", "Unverified", None))
        mem = frappe.get_all("TC Organisation Membership", {"person": person.name}, ["organisation", "state", "membership_type", "evidence"])
        self.assertEqual({m.organisation for m in mem}, {self.w.orgs["TESSERACT"], self.w.orgs["SKWAD"], self.w.orgs["IXG"]})
        self.assertTrue(all(m.state == "Proposed" and m.membership_type == "Secondary" for m in mem))  # no primary employer inferred
        self.assertTrue(all("participation only" in m.evidence for m in mem))
        self.assertEqual(frappe.db.get_value("TC Person", person.name, "region"), self.w.regions["ID"])

    def test_imported_people_have_no_business_access_even_with_a_user(self):
        r = self.stage()
        imports.confirm(r["batch"], CHANNEL_MAP)
        person = frappe.get_doc("TC Person", {"slack_handle": "a.one"})
        from tesseract_central.seed.synthetic import make_user

        user = make_user("imported_a", "Imported A")
        frappe.db.set_value("TC Person", person.name, "user", user)  # a user exists, but nobody verified the identity
        access.invalidate()
        self.assertFalse(access.get_context(user).has_access)

    def test_reimport_of_same_workbook_is_idempotent(self):
        data = workbook_bytes()
        r1 = self.stage(data)
        imports.confirm(r1["batch"], CHANNEL_MAP)
        people, members, rows = (frappe.db.count(d) for d in ("TC Person", "TC Organisation Membership", "TC Import Row"))
        r2 = self.stage(data)
        self.assertTrue(r2["reused"])
        self.assertEqual(r2["batch"], r1["batch"])
        c2 = imports.confirm(r2["batch"], CHANNEL_MAP)
        self.assertEqual(c2["people_created"], 0)
        self.assertEqual((frappe.db.count("TC Person"), frappe.db.count("TC Organisation Membership"), frappe.db.count("TC Import Row")), (people, members, rows))

    def test_changed_workbook_matches_existing_people_without_duplicating(self):
        r1 = self.stage()
        imports.confirm(r1["batch"], CHANNEL_MAP)
        people = frappe.db.count("TC Person")
        changed = [row if row[1] != "@a.one" else ("a1", "@a.one", "Alpha One", "Engineering", "India", "Suggested match", "Tesseract + SKWAD", [Y, Y, Y, None, None, None, None]) for row in ROWS]
        r2 = self.stage(workbook_bytes(changed))
        self.assertFalse(r2["reused"])
        self.assertEqual(r2["plan"]["would_update_people"], 5)
        c = imports.confirm(r2["batch"], CHANNEL_MAP)
        self.assertEqual(c["people_created"], 0)
        self.assertEqual(frappe.db.count("TC Person"), people)
        self.assertEqual(frappe.db.count("TC Organisation Membership", {"person": frappe.db.get_value("TC Person", {"slack_handle": "a.one"}, "name")}), 2)

    def test_omission_in_a_later_export_never_revokes_or_deletes(self):
        r1 = self.stage()
        imports.confirm(r1["batch"], CHANNEL_MAP)
        victim = frappe.db.get_value("TC Person", {"slack_handle": "b.two"}, "name")
        r2 = self.stage(workbook_bytes([row for row in ROWS if row[1] != "@b.two"]))
        imports.confirm(r2["batch"], CHANNEL_MAP)
        self.assertTrue(frappe.db.exists("TC Person", victim))
        self.assertEqual(frappe.db.get_value("TC Person", victim, "status"), "Pending Verification")

    def test_unknown_channel_mapping_organisation_is_rejected(self):
        r = self.stage()
        with self.assertRaises(TCValidationError):
            imports.confirm(r["batch"], {"Tesseract org-int": "NOPE"})

    def test_only_administrators_can_import(self):
        self.as_user("eng_a")
        with self.assertRaises(TCForbidden):
            imports.stage_workbook(workbook_bytes(), "x.xlsx")
        self.as_user("hod_eng_t")
        with self.assertRaises(TCForbidden):
            imports.preview("TCIB-00001")

    def test_malformed_and_oversized_files_are_rejected(self):
        with self.assertRaises(TCValidationError):
            imports.stage_workbook(b"not an excel file", "x.xlsx")
        with self.assertRaises(TCValidationError):
            imports.stage_workbook(workbook_bytes(headers=["Foo", "Bar", "Baz"] + HEADERS[3:]), "x.xlsx")
        with self.assertRaises(TCValidationError):
            imports.stage_workbook(b"0" * (imports.max_bytes() + 1), "big.xlsx")

    def test_blank_flags_are_not_treated_as_absence_or_revocation(self):
        r = self.stage()
        s = r["summary"]
        # only 'Yes' cells count; blank cells are simply unrecorded
        self.assertEqual(s["participation_by_channel"]["SKWAD AI"], 1)
        self.assertNotIn("IXG wall/CCV", s["participation_by_channel"])

    def test_import_actions_are_audited(self):
        r = self.stage()
        imports.confirm(r["batch"], CHANNEL_MAP)
        actions = set(frappe.db.get_all("TC Audit Event", {"ref_name": r["batch"]}, pluck="action"))
        self.assertTrue({"import.stage", "import.confirm"} <= actions)
