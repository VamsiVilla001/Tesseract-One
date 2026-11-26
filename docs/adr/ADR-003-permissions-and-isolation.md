# ADR-003 — Permission and isolation model

Status: Accepted · Spec: handoff §10, §14 · Detail: `docs/security/permission-model.md`

- **Deny by default.** `permissions/access.py` resolves an `AccessContext` from a *verified, active* `TC Person` linked to an enabled user. Slack-only, unverified, quarantined, proposed-only identities resolve to no access. Cached per user in Redis; invalidated on every access-data change.
- **One scope definition.** `ticket_scope_sql()` is the single definition of ticket visibility. The list API, search, suggest, export, board, queue, notifications, `permission_query_conditions`, `has_permission` and document-level checks all use it; `visible_to()` in tests asserts list and document checks never disagree.
- **RBAC + ABAC + relationships.** Frappe roles are capabilities only (`TC User`, `TC Org Admin`, `TC Ticket Configurator`, `TC Auditor`, `TC Scoped Viewer`, `TC Ticket Manager`, `TC Case Handler`, `TC Client User`). Scope comes from data: memberships, leadership appointments, project membership, role grants, reporting lines, case grants. Roles only gate generic DocType access; a stale role grants nothing because the context decides.
- **Restricted tickets** are visible only to explicit participants and per-case grants (not CEO, HOD, managers, auditors). An *Excluded (Conflict)* participant is denied everywhere. Watchers get no access. Reporting lines never open *Participants-only* or *Restricted* tickets.
- **Clients** use a separate portal API with a strict projection; no DocPerm on tickets at all, so generic REST/Desk cannot leak internal fields. Unauthorised and missing IDs are indistinguishable (404). Publication to a client is an explicit audited manager action.
- **Administrator / System Manager** have no TC person and therefore no business-data access through TC APIs; `Administrator` remains an infrastructure break-glass identity (Frappe bypasses doc hooks for it) — operating procedure needed (open item).
- **Writes** only through the service layer (`service_write()` guard + controller `validate` + `has_permission` denying generic write/create/delete). Events, audit rows and ticket history are append-only.
- Input caps, parameterised queries, whitelisted sort/filter, sanitised HTML, CSV formula-injection guard, per-user rate limits.
