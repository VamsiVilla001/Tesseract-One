"""Install / migrate hooks: capability roles, UTC enforcement, composite indexes, baseline config."""
import frappe

from tesseract_central.permissions import roles as R

# (doctype, fields, index_name) - handoff section 9 index guidance; verified with EXPLAIN in docs/runbooks.
COMPOSITE_INDEXES = [
    # ticket lists filter and sort on the canonical state_group (benchmarked in ADR-007)
    ("TC Ticket", ["responsible_org", "state_group", "current_due_at"], "tc_ix_ticket_org_group_due"),
    ("TC Ticket", ["accountable_owner", "state_group", "current_due_at"], "tc_ix_ticket_owner_group_due"),
    ("TC Ticket", ["requester", "state_group"], "tc_ix_ticket_requester_group"),
    ("TC Ticket", ["requesting_org", "state_group"], "tc_ix_ticket_reqorg_group"),
    ("TC Ticket", ["project", "state_group"], "tc_ix_ticket_project_group"),
    ("TC Ticket", ["external_organisation", "client_visible"], "tc_ix_ticket_client_visibility"),
    ("TC Ticket", ["responsible_unit_scope", "state_group"], "tc_ix_ticket_scope_group"),
    ("TC Organisation Membership", ["person", "organisation", "state"], "tc_ix_orgmem_person_org_state"),
    ("TC Unit Membership", ["person", "unit_scope", "state"], "tc_ix_unitmem_person_scope_state"),
    ("TC Role Grant", ["person", "state"], "tc_ix_grant_person_state"),
    ("TC Reporting Relationship", ["manager", "state"], "tc_ix_report_manager_state"),
    ("TC Reporting Relationship", ["person", "state"], "tc_ix_report_person_state"),
    ("TC Leadership Appointment", ["person", "state"], "tc_ix_lead_person_state"),
    ("TC Project Membership", ["person", "state"], "tc_ix_projmem_person_state"),
    ("TC Client Membership", ["person", "state"], "tc_ix_clientmem_person_state"),
    ("TC Delegated Authority", ["delegate", "state"], "tc_ix_deleg_delegate_state"),
    ("TC Ticket Event", ["ticket", "sequence"], "tc_ix_event_ticket_seq"),
    ("TC Ticket Assignment", ["ticket", "state"], "tc_ix_assign_ticket_state"),
    ("TC Ticket Assignment", ["person", "assignment_role", "state"], "tc_ix_assign_person_role_state"),
    ("TC Ticket Participant", ["ticket", "person", "state"], "tc_ix_part_ticket_person_state"),
    ("TC Ticket Participant", ["person", "state"], "tc_ix_part_person_state"),
    ("TC Ticket Approval", ["approver", "state"], "tc_ix_approval_approver_state"),
    ("TC Ticket Approval", ["ticket", "state"], "tc_ix_approval_ticket_state"),
    ("TC Ticket Relationship", ["related_ticket", "relation_type"], "tc_ix_rel_related_type"),
    ("TC Ticket Relationship", ["ticket", "relation_type"], "tc_ix_rel_ticket_type"),
    ("TC Ticket Comment", ["ticket", "creation"], "tc_ix_comment_ticket_created"),
    ("TC Import Row", ["batch", "row_no"], "tc_ix_importrow_batch_row"),
    ("TC Outbox Event", ["state", "next_attempt_at"], "tc_ix_outbox_state_next"),
]
# superseded by the state_group variants above
OBSOLETE_INDEXES = [
    ("TC Ticket", "tc_ix_ticket_org_status_due"), ("TC Ticket", "tc_ix_ticket_owner_status_due"),
    ("TC Ticket", "tc_ix_ticket_project_status"), ("TC Ticket Assignment", "tc_ix_assign_person_state"),
]


def after_install():
    ensure_roles()
    ensure_utc()
    ensure_indexes()
    from tesseract_central.seed.loader import load_baseline_config

    load_baseline_config()
    from tesseract_central.setup import branding

    branding.apply()
    frappe.db.commit()


def after_migrate():
    ensure_roles()
    from tesseract_central.seed.loader import load_settings

    load_settings()
    ensure_indexes()
    from tesseract_central.setup import branding

    branding.apply()


def ensure_roles():
    for name in R.ALL_ROLES:
        if frappe.db.exists("Role", name):
            continue
        frappe.get_doc(
            {
                "doctype": "Role",
                "role_name": name,
                "desk_access": 0 if name == R.ROLE_CLIENT else 1,
                "is_custom": 1,
            }
        ).insert(ignore_permissions=True)


def ensure_utc():
    """TC stores UTC instants; business time is derived from calendar snapshots (ADR-001)."""
    frappe.db.set_single_value("System Settings", "time_zone", "UTC")


def ensure_fulltext():
    """FULLTEXT on ticket subject (search). Migration-time DDL, idempotent; Frappe has no FULLTEXT facility."""
    if not frappe.db.table_exists("TC Ticket"):
        return
    exists = frappe.db.sql(
        "select 1 from information_schema.statistics where table_schema = database() and table_name = 'tabTC Ticket' "
        "and index_name = 'tc_ft_ticket_subject'"
    )
    if not exists:
        frappe.db.sql_ddl("alter table `tabTC Ticket` add fulltext index tc_ft_ticket_subject (subject)")


def ensure_indexes():
    ensure_fulltext()
    for doctype, name in OBSOLETE_INDEXES:
        if frappe.db.table_exists(doctype) and frappe.db.sql(
            "select 1 from information_schema.statistics where table_schema = database() and table_name = %s and index_name = %s",
            (f"tab{doctype}", name),
        ):
            frappe.db.sql_ddl(f"alter table `tab{doctype}` drop index `{name}`")
    for doctype, fields, name in COMPOSITE_INDEXES:
        if not frappe.db.table_exists(doctype):
            continue
        try:
            frappe.db.add_index(doctype, fields, name)
        except Exception:  # pragma: no cover - index creation must not block migration
            frappe.log_error(title=f"TC index {name} failed", message=frappe.get_traceback())
