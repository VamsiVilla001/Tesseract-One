"""Slice 3 (partial): versioned ticket types / workflows, immutability, pinning, config permissions."""
import copy

import frappe

from tesseract_central.seed.loader import _load, load_workflow
from tesseract_central.tc_ticketing import service
from tesseract_central.tests.base import TCTestCase
from tesseract_central.utils.common import TCValidationError


class TestWorkflowConfig(TCTestCase):
    def wf_spec(self, **over):
        spec = copy.deepcopy(_load("workflow_standard.json"))
        spec.update(over)
        return spec

    def new_workflow_doc(self, spec):
        return frappe.get_doc({"doctype": "TC Workflow", **{k: spec[k] for k in ("workflow_code", "version", "title", "states", "transitions")}, "status": "Draft"})

    def test_published_workflow_is_immutable(self):
        wf = frappe.get_doc("TC Workflow", "tc-standard-v1")
        wf.title = "changed"
        with self.assertRaises(TCValidationError):
            wf.save()
        with self.assertRaises(TCValidationError):
            wf.delete()

    def test_workflow_validation_rules(self):
        base = self.wf_spec(workflow_code="bad", version=1)
        no_initial = copy.deepcopy(base)
        for s in no_initial["states"]:
            s.pop("is_initial", None)
        with self.assertRaises(TCValidationError):
            self.new_workflow_doc(no_initial).insert()
        unreachable = copy.deepcopy(base)
        unreachable["states"].append({"state_key": "orphan", "label": "Orphan", "state_group": "Open"})
        with self.assertRaises(TCValidationError):
            self.new_workflow_doc(unreachable).insert()
        bad_actor = copy.deepcopy(base)
        bad_actor["transitions"][0]["allowed_actors"] = "Everyone"
        with self.assertRaises(TCValidationError):
            self.new_workflow_doc(bad_actor).insert()
        bad_state = copy.deepcopy(base)
        bad_state["transitions"][0]["to_state"] = "nowhere"
        with self.assertRaises(TCValidationError):
            self.new_workflow_doc(bad_state).insert()
        dup = copy.deepcopy(base)
        dup["transitions"].append(copy.deepcopy(dup["transitions"][0]))
        with self.assertRaises(TCValidationError):
            self.new_workflow_doc(dup).insert()

    def test_tickets_keep_their_workflow_and_schema_version(self):
        t_old = self.mk("content_a", ticket_type="technical-incident", custom_fields={"severity": "Sev2", "affected_system": "x"})["ticket"]
        # publish workflow v2 (adds a state) and schema v2 (adds a required field)
        spec = self.wf_spec(version=2, title="Standard v2")
        spec["states"].append({"state_key": "qa", "label": "QA", "state_group": "Review"})
        spec["transitions"].append({"action_key": "to_qa", "label": "Send to QA", "from_state": "in_progress", "to_state": "qa", "allowed_actors": "Accountable Owner"})
        spec["transitions"].append({"action_key": "qa_back", "label": "Back", "from_state": "qa", "to_state": "in_progress", "allowed_actors": "Accountable Owner"})
        frappe.set_user("Administrator")
        wf2 = load_workflow(spec)
        self.assertEqual(wf2, "tc-standard-v2")
        tv = frappe.get_doc(
            {"doctype": "TC Ticket Type Version", "ticket_type": "technical-incident", "version": 2, "status": "Draft", "workflow": wf2,
             "default_visibility": "Unit", "fields": [{"field_key": "severity", "field_label": "Severity", "field_type": "Choice", "is_required": 1, "choices": "Sev1\nSev2"},
                                                      {"field_key": "affected_system", "field_label": "System", "field_type": "Text", "is_required": 1},
                                                      {"field_key": "runbook", "field_label": "Runbook", "field_type": "Text", "is_required": 1}]}
        ).insert()
        tv.status = "Published"
        tv.save()
        self.assertEqual(frappe.db.get_value("TC Ticket Type", "technical-incident", "current_version"), 2)
        # old ticket: still on v1 workflow/schema and unaffected
        row = frappe.db.get_value("TC Ticket", t_old, ["type_version", "workflow"], as_dict=True)
        self.assertEqual((row.type_version, row.workflow), (1, "tc-standard-v1"))
        # new tickets use v2 and its new required field
        self.as_user("content_a")
        with self.assertRaises(TCValidationError):
            service.create_ticket(self.ticket_data(ticket_type="technical-incident", custom_fields={"severity": "Sev1", "affected_system": "x"}))
        t_new = service.create_ticket(self.ticket_data(ticket_type="technical-incident", custom_fields={"severity": "Sev1", "affected_system": "x", "runbook": "rb-1"}))["ticket"]
        row = frappe.db.get_value("TC Ticket", t_new, ["type_version", "workflow"], as_dict=True)
        self.assertEqual((row.type_version, row.workflow), (2, "tc-standard-v2"))
        # the old ticket keeps working through its own pinned workflow
        self.assign_and_accept(t_old)
        self.assertEqual(self.status(t_old), "in_progress")

    def test_published_type_version_is_immutable_and_needs_published_workflow(self):
        tv = frappe.get_doc("TC Ticket Type Version", "bug-S1")
        tv.default_priority = "Critical"
        with self.assertRaises(TCValidationError):
            tv.save()
        draft_wf = frappe.get_doc({"doctype": "TC Workflow", **{k: self.wf_spec(workflow_code="draft-only")[k] for k in ("workflow_code", "version", "title", "states", "transitions")}, "status": "Draft"}).insert()
        v = frappe.get_doc({"doctype": "TC Ticket Type Version", "ticket_type": "task", "version": 9, "status": "Published", "workflow": draft_wf.name})
        with self.assertRaises(TCValidationError):
            v.insert()

    def test_schema_definition_validation(self):
        def version(fields, n):
            return frappe.get_doc({"doctype": "TC Ticket Type Version", "ticket_type": "task", "version": n, "status": "Draft", "workflow": "tc-standard-v1", "fields": fields})

        with self.assertRaises(TCValidationError):
            version([{"field_key": "Bad Key!", "field_label": "x", "field_type": "Text"}], 20).insert()
        with self.assertRaises(TCValidationError):
            version([{"field_key": "c", "field_label": "x", "field_type": "Choice"}], 21).insert()
        with self.assertRaises(TCValidationError):
            version([{"field_key": "a", "field_label": "x", "field_type": "Text"}, {"field_key": "a", "field_label": "y", "field_type": "Text"}], 22).insert()
        with self.assertRaises(TCValidationError):
            version([{"field_key": "r", "field_label": "x", "field_type": "Reference", "choices": "No Such DocType"}], 23).insert()

    def test_typed_field_validation(self):
        self.make_type("typed", "Unit", fields=[
            {"field_key": "qty", "field_label": "Qty", "field_type": "Number"},
            {"field_key": "when", "field_label": "When", "field_type": "Date"},
            {"field_key": "kind", "field_label": "Kind", "field_type": "Choice", "choices": "a\nb"},
        ])
        self.as_user("content_a")
        for bad in ({"qty": "lots"}, {"when": "tomorrow"}, {"kind": "c"}):
            with self.assertRaises(TCValidationError):
                service.create_ticket(self.ticket_data(ticket_type="typed", custom_fields=bad))
        ok = service.create_ticket(self.ticket_data(ticket_type="typed", custom_fields={"qty": "3", "when": "2030-05-01", "kind": "a"}))
        self.assertTrue(ok["ticket"])

    def test_only_configurators_can_edit_configuration(self):
        for key, expected in (("configurator", True), ("eng_a", False), ("orgadmin", False), ("hod_eng_t", False)):
            self.assertEqual(frappe.has_permission("TC Ticket Type", "write", user=self.w.users[key]), expected, key)
            self.assertEqual(frappe.has_permission("TC Workflow", "create", user=self.w.users[key]), expected, key)
        self.assertTrue(frappe.has_permission("TC Ticket Type", "read", user=self.w.users["eng_a"]))

    def test_no_arbitrary_code_in_configuration(self):
        # conditions/actions are enumerated data; unknown effects and actors are rejected
        spec = self.wf_spec(workflow_code="evil", version=1)
        spec["transitions"][0]["effect"] = "__import__('os').system('id')"
        with self.assertRaises(Exception):
            self.new_workflow_doc(spec).insert()
