"""Capability roles. These are *capabilities*, never organisational structure.

Who holds a capability, and over which organisation / unit / project / case, is data
(TC Role Grant, TC Leadership Appointment, TC Project Membership) and never hard-coded.
"""

ROLE_USER = "TC User"  # baseline: verified, active internal person
ROLE_CLIENT = "TC Client User"  # baseline: verified external client member
ROLE_ORG_ADMIN = "TC Org Admin"  # manages org/identity/import data (no routine ticket browsing)
ROLE_CONFIGURATOR = "TC Ticket Configurator"  # manages ticket types and workflows
ROLE_AUDITOR = "TC Auditor"  # read-only within granted scope
ROLE_SCOPED_VIEWER = "TC Scoped Viewer"  # read-only operational visibility within granted scope
ROLE_TICKET_MANAGER = "TC Ticket Manager"  # triage / assign / manage tickets within granted scope
ROLE_CASE_HANDLER = "TC Case Handler"  # explicitly assigned restricted case only

ALL_ROLES = (
    ROLE_USER,
    ROLE_CLIENT,
    ROLE_ORG_ADMIN,
    ROLE_CONFIGURATOR,
    ROLE_AUDITOR,
    ROLE_SCOPED_VIEWER,
    ROLE_TICKET_MANAGER,
    ROLE_CASE_HANDLER,
)

# Roles that may appear in a TC Role Grant (scoped by org / unit / project / client / case).
GRANTABLE_ROLES = (ROLE_AUDITOR, ROLE_SCOPED_VIEWER, ROLE_TICKET_MANAGER, ROLE_CASE_HANDLER)
VIEW_ROLES = GRANTABLE_ROLES
MANAGE_ROLES = (ROLE_TICKET_MANAGER, ROLE_CASE_HANDLER)
READ_ONLY_ROLES = (ROLE_AUDITOR, ROLE_SCOPED_VIEWER)

# Frappe roles that TC manages on a user's behalf (sync_user_roles only ever touches these).
MANAGED_ROLES = (ROLE_USER, ROLE_CLIENT, *GRANTABLE_ROLES)
