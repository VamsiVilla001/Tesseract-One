"""Idempotent loaders for baseline *configuration* (ticket types, workflow).

Baseline config is product default content stored as ordinary, versioned, editable DATA.
No organisation, person, department, role holder or permission is created here.
"""
from __future__ import annotations

import json
import os

import frappe

_DIR = os.path.join(os.path.dirname(__file__), "baseline")


def _load(name):
    with open(os.path.join(_DIR, name), encoding="utf-8") as fh:
        return json.load(fh)


def load_settings():
    from tesseract_central.utils import config

    base = config.baseline()
    for p in base["priorities"]:
        if not frappe.db.exists("TC Priority", p["priority_name"]):
            frappe.get_doc({"doctype": "TC Priority", "is_active": 1, **p}).insert(ignore_permissions=True)
    doc = frappe.get_doc("TC Settings")
    if not doc.count_cap:  # first install: copy the shipped baseline into the editable record
        doc.update(base["settings"])
        doc.set("rate_limits", base["rate_limits"])
        doc.import_profile_json = json.dumps(base["import_profile"], indent=1)
        doc.save(ignore_permissions=True)


def load_baseline_config():
    load_settings()
    wf_name = load_workflow(_load("workflow_standard.json"))
    load_ticket_types(_load("ticket_types.json"), wf_name)


def load_workflow(spec: dict) -> str:
    name = f"{spec['workflow_code']}-v{spec['version']}"
    if frappe.db.exists("TC Workflow", name):
        return name
    doc = frappe.get_doc(
        {
            "doctype": "TC Workflow",
            "workflow_code": spec["workflow_code"],
            "version": spec["version"],
            "title": spec["title"],
            "description": spec.get("description"),
            "status": "Draft",
            "states": spec["states"],
            "transitions": spec["transitions"],
        }
    )
    doc.flags.ignore_permissions = True
    doc.insert()
    doc.status = "Published"
    doc.save(ignore_permissions=True)
    return doc.name


def load_ticket_types(spec: dict, workflow_name: str):
    for c in spec["categories"]:
        if not frappe.db.exists("TC Ticket Category", c["category_code"]):
            frappe.get_doc({"doctype": "TC Ticket Category", **c}).insert(ignore_permissions=True)
    for t in spec["types"]:
        if not frappe.db.exists("TC Ticket Type", t["type_code"]):
            frappe.get_doc(
                {
                    "doctype": "TC Ticket Type",
                    "type_code": t["type_code"],
                    "type_label": t["type_label"],
                    "category": t["category"],
                    "is_active": t.get("is_active", 1),
                }
            ).insert(ignore_permissions=True)
        vname = f"{t['type_code']}-S1"
        if frappe.db.exists("TC Ticket Type Version", vname):
            continue
        doc = frappe.get_doc(
            {
                "doctype": "TC Ticket Type Version",
                "ticket_type": t["type_code"],
                "version": 1,
                "status": "Draft",
                "workflow": workflow_name,
                "default_priority": t.get("default_priority", "Medium"),
                "default_visibility": t.get("default_visibility", "Unit"),
                "requires_acceptance_criteria": t.get("requires_acceptance_criteria", 0),
                "allows_client_visibility": t.get("allows_client_visibility", 0),
                "fields": t.get("fields", []),
            }
        )
        doc.insert(ignore_permissions=True)
        doc.status = "Published"
        doc.save(ignore_permissions=True)
