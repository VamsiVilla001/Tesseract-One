app_name = "tesseract_central"
app_title = "Tesseract Central"
app_publisher = "Tesseract Central"
app_description = "Everything-as-a-Ticket organisational operating system"
app_email = "dev@example.invalid"
app_license = "unlicensed"
required_apps = []

app_logo_url = "/assets/tesseract_central/brand/logomark.svg"
app_include_css = ["/assets/tesseract_central/css/tc_brand.css"]
app_include_js = ["/assets/tesseract_central/js/tc_desk.js?v=2"]  # bump v when the file changes: browsers cache it
web_include_css = ["/assets/tesseract_central/css/tc_brand.css"]

after_install = "tesseract_central.setup.install.after_install"
after_migrate = "tesseract_central.setup.install.after_migrate"

# The operational UI is a Vue SPA served from /tc (see frontend/).
website_route_rules = [{"from_route": "/tc/<path:app_path>", "to_route": "tc"}]

# ---------------------------------------------------------------- permissions
# permission_query_conditions only guard frappe.get_list / list views. Every custom
# endpoint ALSO enforces the same scope predicate explicitly (docs/security/permission-model.md).
permission_query_conditions = {
    "TC Ticket": "tesseract_central.permissions.hooks.ticket_query_conditions",
    "TC Ticket Comment": "tesseract_central.permissions.hooks.comment_query_conditions",
    "TC Ticket Event": "tesseract_central.permissions.hooks.event_query_conditions",
    "TC Ticket Assignment": "tesseract_central.permissions.hooks.assignment_query_conditions",
    "TC Ticket Participant": "tesseract_central.permissions.hooks.participant_query_conditions",
    "TC Ticket Relationship": "tesseract_central.permissions.hooks.relationship_query_conditions",
    "TC Ticket Approval": "tesseract_central.permissions.hooks.approval_query_conditions",
    "TC Ticket Attachment": "tesseract_central.permissions.hooks.attachment_query_conditions",
    "TC Ticket SLA Instance": "tesseract_central.permissions.hooks.sla_query_conditions",
}

has_permission = {
    "TC Ticket": "tesseract_central.permissions.hooks.ticket_has_permission",
    "TC Ticket Comment": "tesseract_central.permissions.hooks.child_has_permission",
    "TC Ticket Event": "tesseract_central.permissions.hooks.child_has_permission",
    "TC Ticket Assignment": "tesseract_central.permissions.hooks.child_has_permission",
    "TC Ticket Participant": "tesseract_central.permissions.hooks.child_has_permission",
    "TC Ticket Relationship": "tesseract_central.permissions.hooks.child_has_permission",
    "TC Ticket Approval": "tesseract_central.permissions.hooks.child_has_permission",
    "TC Ticket Attachment": "tesseract_central.permissions.hooks.child_has_permission",
    "TC Ticket SLA Instance": "tesseract_central.permissions.hooks.child_has_permission",
}

# --------------------------------------------------------------------- events
_AUDITED = [
    "TC Organisation", "TC Region", "TC Organisation Unit", "TC Unit Scope", "TC Person",
    "TC Organisation Membership", "TC Unit Membership", "TC Reporting Relationship",
    "TC Leadership Appointment", "TC Delegated Authority", "TC Role Grant",
    "TC External Organisation", "TC Client Membership", "TC Project", "TC Project Membership",
    "TC Workflow", "TC Ticket Type", "TC Ticket Type Version", "TC Working Calendar", "TC SLA Policy", "TC Escalation Policy",
]
doc_events = {
    doctype: {
        "on_update": "tesseract_central.permissions.hooks.on_access_doc_change",
        "after_insert": "tesseract_central.permissions.hooks.on_access_doc_change",
        "on_trash": "tesseract_central.permissions.hooks.on_access_doc_change",
    }
    for doctype in _AUDITED
}

scheduler_events = {
    "cron": {
        "* * * * *": [
            "tesseract_central.tc_ticketing.outbox.process_outbox",
            "tesseract_central.tc_ticketing.sla.run_sweeps",
        ],
    },
    "daily": [
        "tesseract_central.permissions.access.expire_effective_dates",
        "tesseract_central.tc_admin.retention.purge",
    ],
}

# Never ship rows by fixtures: organisations, people, departments, workflows and
# permissions are DATA (see tesseract_central/seed and docs/runbooks/seeding.md).
fixtures = []
