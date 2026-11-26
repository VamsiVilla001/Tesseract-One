# Permission model and matrix

Implementation: `permissions/access.py`, `permissions/hooks.py`; proven by `tests/test_visibility_matrix.py`, `test_portal_isolation.py`, `test_org_identity.py`.

## Ticket visibility (internal) — evaluated at request time, effective-dated
Let *participant* = requester, accountable owner, active assignee, or active Contributor/Reviewer/Approver. *Watcher* grants nothing.

| Visibility | Who can see (besides participants) |
|---|---|
| Organisation | everyone with an active membership of the responsible org |
| Unit | members of the responsible unit scope |
| Project | members of the ticket's project |
| Participants | participants only |
| Restricted | participants and holders of a **Case** grant only |

Always added for non-Restricted tickets: HOD/lead appointments covering the responsible scope/org (descendants optional), PMs of the project, Role-Grant holders (Auditor/Scoped Viewer/Ticket Manager) whose scope covers the ticket, delegates of Assign/Triage; reporting managers see subordinates' work only for Project/Unit/Organisation visibility. **Excluded (Conflict)** participants are denied regardless. Drafts: requester only. The organisation switcher narrows results further and only accepts active authorised organisations.

## Authority ("manage")
Triage/assign/route/waive/revise-deadline/publish/add participants require manage authority: Ticket Manager/Case Handler grant, HOD/lead appointment, project PM or delegation covering the ticket — and visibility. Owners may reassign (with reason), manage relationships and Contributor/Watcher participants.

## Roles
| Role | Purpose | Business-data access |
|---|---|---|
| TC User | baseline for verified internal people | none by itself |
| TC Org Admin | org/identity/import data | no tickets |
| TC Ticket Configurator | types & workflows | no tickets |
| TC Auditor / Scoped Viewer | read-only within grant scope | scoped |
| TC Ticket Manager | manage within grant scope | scoped |
| TC Case Handler | one explicit restricted case | that case |
| TC Client User | portal API | published tickets in own client/project scope, projected |
| System Manager / Administrator | infrastructure | none through TC APIs |

Roles are synchronised from effective grants (only `TC *` roles are touched) and never grant scope.

## Negative cases covered by tests
Slack-only/quarantined/proposed identities; guessed or missing IDs (identical 404); other business unit; expired membership/grant; conflict exclusion; watcher; restricted vs CEO/HOD/auditor; client A vs B and internal notes/files/relatives; client on internal APIs; generic REST write/delete; ordinary users reading identity/grant tables; System Manager; SQL-injection in sort/filter; search/suggest/export scoping.
