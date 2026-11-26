"""Workbook import: stage -> preview (dry run) -> confirm. Phase 0 only ever creates *unverified*
people and *proposed* memberships; activation is a separate administrator/HR act.

Rules from the handoff (section 2.4):
 - raw values, checksum, source file/sheet/row are retained; originals are never overwritten
 - names are normalised for *candidate matching only*; a name alone never merges identities
 - blank flags mean 'no recorded membership', not proof of absence
 - re-import of the same workbook is idempotent (no duplicate people/memberships)
 - nothing is revoked or deleted because a later export omits a row
 - unresolved rows stay quarantined and never receive business-data access
"""
from __future__ import annotations

import hashlib
import io
import json
import re
from collections import Counter

import frappe

from tesseract_central.utils import config
from tesseract_central.utils.common import (
    TCForbidden,
    TCValidationError,
    audit,
    throw,
    utcnow,
)

def max_bytes() -> int:
    return config.get_int("import_max_mb") * 1024 * 1024


def _match_map() -> dict:
    return config.import_profile()["match_status"]


def _truthy() -> tuple:
    return tuple(config.import_profile()["truthy"])


def _norm(value) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().casefold()


def _handle(value) -> str:
    return _norm(value).lstrip("@")


def _require_admin():
    if "TC Org Admin" not in frappe.get_roles():
        throw(TCForbidden, "Only organisation administrators can use imports.")


# ------------------------------------------------------------------------- parsing
def parse_workbook(content: bytes, sheet: str | None = None) -> dict:
    if len(content) > max_bytes():
        throw(TCValidationError, "The workbook is too large.", field="file")
    try:
        import openpyxl

        wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception:
        throw(TCValidationError, "The file is not a readable .xlsx workbook.", field="file")
    names = wb.sheetnames
    prof = config.import_profile()
    target = sheet if sheet in names else next((n for n in names if n in prof["sheets"]), None)
    if not target:
        throw(TCValidationError, f"No supported sheet found (looked for {prof['sheets']}; found {names}).", field="sheet")
    ws = wb[target]
    rows = list(ws.iter_rows(values_only=True))
    if len(rows) < 2:
        throw(TCValidationError, "The sheet has no data rows.", field="sheet")
    if len(rows) - 1 > config.get_int("import_max_rows"):
        throw(TCValidationError, f"Too many rows (max {config.get_int('import_max_rows')}).", field="sheet")
    headers = [str(h).strip() if h is not None else "" for h in rows[0]]
    low = [h.casefold() for h in headers]
    if not ({c.casefold() for c in prof["name_columns"]} & set(low)):
        throw(TCValidationError, f"Expected one of these columns: {prof['name_columns']}.", field="sheet")
    flag_cols = [h for h, l in zip(headers, low) if l and l not in set(prof["base_columns"])]
    out = []
    for i, r in enumerate(rows[1:], start=2):  # row numbers match the spreadsheet
        cells = {h: r[j] for j, h in enumerate(headers) if h and j < len(r)}
        if not any(v not in (None, "") for v in cells.values()):
            continue
        out.append((i, cells))
    return {"sheet": target, "headers": headers, "flag_columns": flag_cols, "rows": out}


def _cell(cells: dict, *names):
    lowmap = {k.casefold(): v for k, v in cells.items()}
    for n in names:
        v = lowmap.get(n.casefold())
        if v not in (None, ""):
            return v
    return None


def _flags(cells: dict, flag_cols) -> list[str]:
    return [c for c in flag_cols if str(cells.get(c) or "").strip().casefold() in _truthy()]


def _group(flag: str) -> str:
    f = flag.casefold()
    return "SKWAD" if f.startswith("skwad") else "IXG" if f.startswith("ixg") else "Tesseract"


def analyse(parsed: dict) -> dict:
    """Pure function (no DB writes): totals that must reconcile with the source workbook."""
    rows = parsed["rows"]
    obs, match, depts, regions = Counter(), Counter(), Counter(), Counter()
    group_counts, flag_counts = Counter(), Counter()
    mismatches, names = [], Counter()
    for rn, cells in rows:
        flags = _flags(cells, parsed["flag_columns"])
        groups = sorted({_group(f) for f in flags}, key=lambda g: ("Tesseract", "SKWAD", "IXG").index(g))
        computed = " + ".join(groups) if groups else "None recorded"
        obs[computed] += 1
        for g in groups:
            group_counts[g] += 1
        for f in flags:
            flag_counts[f] += 1
        declared = _cell(cells, "Observed membership")
        if declared and _norm(declared) != _norm(computed):
            mismatches.append({"row": rn, "declared": declared, "computed": computed})
        match[_match_map().get(_norm(_cell(cells, "Match status")), "No Clear Match" if _cell(cells, "Match status") else "Suggested Match")] += 1
        depts[str(_cell(cells, "Department") or "(none)")] += 1
        regions[str(_cell(cells, "Region") or "(none)")] += 1
        key = _norm(_cell(cells, *config.import_profile()["name_columns"]))
        if key:
            names[key] += 1
    dupes = sorted(k for k, c in names.items() if c > 1)
    return {
        "total_accounts": len(rows),
        "observed_membership": dict(obs),
        "participation_by_group": dict(group_counts),
        "participation_by_channel": dict(flag_counts),
        "match_status": dict(match),
        "departments": dict(depts),
        "regions": dict(regions),
        "duplicate_name_candidates": dupes,
        "membership_column_mismatches": mismatches,
        "primary_company_filled": sum(1 for _, c in rows if _cell(c, "Primary company (confirm)")),
    }


# -------------------------------------------------------------------------- staging
def stage_workbook(content: bytes, filename: str, sheet: str | None = None) -> dict:
    _require_admin()
    checksum = hashlib.sha256(content).hexdigest()
    parsed = parse_workbook(content, sheet)
    batch_key = f"{checksum}|{parsed['sheet']}"
    existing = frappe.db.get_value("TC Import Batch", {"batch_key": batch_key}, "name")
    if existing:
        return {"batch": existing, "reused": True, **preview(existing)}
    summary = analyse(parsed)
    batch = frappe.get_doc(
        {
            "doctype": "TC Import Batch", "source_file": filename[:140], "sheet_name": parsed["sheet"], "checksum": checksum,
            "status": "Staged", "row_count": summary["total_accounts"], "summary_json": json.dumps(summary, sort_keys=True),
            "staged_by": frappe.session.user, "batch_key": batch_key,
        }
    )
    batch.insert(ignore_permissions=True)
    dup_keys = set(summary["duplicate_name_candidates"])
    for rn, cells in parsed["rows"]:
        raw = {k: ("" if v is None else str(v)) for k, v in cells.items()}
        name_key = _norm(_cell(cells, *config.import_profile()["name_columns"]))
        status = _match_map().get(_norm(_cell(cells, "Match status")), "No Clear Match" if _cell(cells, "Match status") else "Suggested Match")
        if name_key in dup_keys and status == "Suggested Match":
            status = "Duplicate Candidate"
        frappe.get_doc(
            {
                "doctype": "TC Import Row", "batch": batch.name, "row_no": rn,
                "display_name": str(_cell(cells, *config.import_profile()["name_columns"]) or "")[:140],
                "normalised_key": name_key[:140], "external_handle": _handle(_cell(cells, *config.import_profile()["handle_columns"]))[:140],
                "match_status": status, "review_status": "Quarantined" if status != "Suggested Match" else "Pending",
                "raw_json": json.dumps(raw, sort_keys=True),
                "row_checksum": hashlib.sha256(json.dumps(raw, sort_keys=True).encode()).hexdigest(),
            }
        ).insert(ignore_permissions=True)
    audit("import.stage", "TC Import Batch", batch.name, after={"rows": summary["total_accounts"], "checksum": checksum})
    return {"batch": batch.name, "reused": False, **preview(batch.name)}


# --------------------------------------------------------------------------- preview
def preview(batch: str, channel_org_map: dict | None = None) -> dict:
    """Dry run: what *would* happen on confirm. Writes nothing."""
    _require_admin()
    b = frappe.get_doc("TC Import Batch", batch)
    rows = frappe.db.get_all("TC Import Row", {"batch": batch}, ["name", "row_no", "display_name", "external_handle", "match_status", "review_status", "matched_person", "raw_json"], order_by="row_no")
    creates, updates, quarantined, unmapped = [], [], [], Counter()
    for r in rows:
        if r.match_status != "Suggested Match":
            quarantined.append({"row": r.row_no, "name": r.display_name, "reason": r.match_status})
            continue
        existing = _find_person(r.external_handle)
        (updates if existing else creates).append({"row": r.row_no, "name": r.display_name, "person": existing})
        raw = json.loads(r.raw_json)
        dept = raw.get("Department")
        if dept and not frappe.db.exists("TC Organisation Unit", {"unit_label": dept}):
            unmapped[dept] += 1
    summary = json.loads(b.summary_json or "{}")
    return {
        "batch": batch, "status": b.status, "checksum": b.checksum, "sheet": b.sheet_name, "summary": summary,
        "plan": {
            "would_create_people": len(creates), "would_update_people": len(updates), "quarantined_rows": len(quarantined),
            "departments_without_unit": dict(unmapped), "creates": creates[:200], "updates": updates[:200], "quarantined": quarantined[:200],
        },
        "notes": [
            "Created people are Pending Verification and cannot access business data.",
            "Memberships are created as Proposed only; an administrator/HR must activate them with evidence.",
            "Blank membership flags mean 'no recorded membership', not proof of absence.",
        ],
    }


def _find_person(handle: str | None):
    if not handle:
        return None
    return frappe.db.get_value("TC Person", {"slack_handle": handle}, "name")


# ---------------------------------------------------------------------------- confirm
def confirm(batch: str, channel_org_map: dict | None = None) -> dict:
    """Create unverified people + proposed memberships for accepted rows. Idempotent."""
    _require_admin()
    b = frappe.get_doc("TC Import Batch", batch)
    channel_org_map = channel_org_map or {}
    for org in set(channel_org_map.values()):
        if not frappe.db.exists("TC Organisation", org):
            throw(TCValidationError, f"Unknown organisation '{org}' in channel mapping.", field="channel_org_map")
    created = updated = memberships = skipped = 0
    for r in frappe.db.get_all("TC Import Row", {"batch": batch}, ["name", "match_status", "review_status", "display_name", "external_handle", "raw_json", "matched_person"]):
        if r.match_status != "Suggested Match" or r.review_status == "Rejected":
            skipped += 1
            continue
        raw = json.loads(r.raw_json)
        person = r.matched_person or _find_person(r.external_handle)
        if not person:
            person = frappe.get_doc(
                {
                    "doctype": "TC Person", "full_name": r.display_name or r.external_handle, "status": "Pending Verification",
                    "identity_state": "Unverified", "slack_handle": r.external_handle,
                    "region": _region_for(raw.get("Region")), "notes": f"Staged from import {batch}, row {r.name}",
                }
            ).insert(ignore_permissions=True)
            person = person.name
            created += 1
        else:
            updated += 1
        for channel, org in channel_org_map.items():
            if str(raw.get(channel) or "").strip().casefold() in _truthy():
                evidence = f"Observed in Slack channel '{channel}' (import {batch}, row {r.name}); participation only, not employment."
                if not frappe.db.exists("TC Organisation Membership", {"person": person, "organisation": org, "state": ["in", ["Proposed", "Active"]]}):
                    frappe.get_doc(
                        {
                            "doctype": "TC Organisation Membership", "person": person, "organisation": org, "membership_type": "Secondary",
                            "state": "Proposed", "evidence": evidence, "source_row": r.name,
                        }
                    ).insert(ignore_permissions=True)
                    memberships += 1
        frappe.db.set_value("TC Import Row", r.name, {"matched_person": person, "review_status": "Accepted", "result_json": json.dumps({"person": person})}, update_modified=False)
    b.status, b.confirmed_at, b.confirmed_by = "Confirmed", utcnow(), frappe.session.user
    b.save(ignore_permissions=True)
    audit("import.confirm", "TC Import Batch", batch, after={"created": created, "updated": updated, "memberships": memberships})
    return {"batch": batch, "people_created": created, "people_matched_existing": updated, "memberships_proposed": memberships, "rows_left_quarantined": skipped}


def _region_for(label):
    if not label:
        return None
    return frappe.db.get_value("TC Region", {"region_name": label}, "name")


def reject_row(row: str, reason: str):
    _require_admin()
    frappe.db.set_value("TC Import Row", row, "review_status", "Rejected")
    audit("import.reject_row", "TC Import Row", row, reason=reason)
