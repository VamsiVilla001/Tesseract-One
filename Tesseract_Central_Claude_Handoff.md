# Tesseract Central — Product, Functional Architecture & Claude Code Handoff

**Version:** 0.1 · **Date:** 2026-11-25 · **Status:** Proposed architecture, ready for foundation/MVP implementation; not a final company policy.

## 0. Instructions to Claude Code

You are the lead software architect and implementation agent for Tesseract Central. Use this document as the initial product specification. Build a working, extensible application, not merely a static UI or mock dashboard. The user wants to work module by module: **Ticketing first, HR second**, then progressively integrate other modules. The minimum organisation, identity, permission and client/project reference services are prerequisites for Ticketing and should be delivered alongside it. Do not build payroll, automated employee ranking, or every module in the first sprint.

1. Inspect the existing repository, branches, README, configuration, dependencies, migrations and tests before changing anything. Preserve existing working functionality; do not assume there is already a codebase. If greenfield, scaffold a separate Frappe app named `tesseract_central`.
2. Read the supplied Excel files before writing import logic. Keep them private; never commit personal data, credentials, or real employee fixtures to a public repository. Use synthetic data for automated tests and screenshots.
3. Verify compatible stable Frappe, ERPNext, HRMS and optional Helpdesk releases and their licenses. Pin versions/commits in an architecture decision record (ADR). Do not install arbitrary latest branches together.
4. Produce a gap assessment, architecture diagram, ADRs, database/DocType definitions, permission matrix, local setup instructions, milestone checklist and tests. Start implementation of Phase 0 and the first end-to-end Ticketing slice immediately, using the defaults here unless an actual blocker requires a decision.
5. Use the existing stack where compatible. Avoid forking or editing upstream Frappe apps. Build through custom DocTypes, hooks, adapters and supported extension points. Record any necessary deviation before implementing it.
6. Deliver each slice with migrations, backend validation, functional UI, error/empty/loading states, permission tests and reproducible setup. Never claim a feature works until tested. Do not deploy production or import real employee records without explicit approval.
7. Maintain `docs/IMPLEMENTATION_STATUS.md` with completed, tested, pending, blocked and decisions-required items. Keep placeholders disabled and clearly marked, not presented as working features.

## 1. Product vision

**Everything-as-a-Ticket (EaaT).** Tesseract Central is an organisational operating system for visibility, operational delivery, accountability, support, performance evidence, and recognition. It is not simply a helpdesk or employee surveillance tool. It must help the CEO and authorised leaders understand:

- Who owns which work, for which organisation, department, client and project?
- What is due, delivered, delayed or blocked, and why?
- What quality was delivered and what feedback was received?
- Which people, teams or processes are dependable, and where is management intervention needed?
- What operational evidence can inform recognition, appraisals and process improvements?

**Everything actionable can be a ticket; not everything is stored as a ticket.** Employee, client, project, asset, payroll and finance master records remain their own domain entities. A ticket is the authoritative work/approval/request lifecycle. A linked domain transaction is the authoritative record of the domain result (e.g. approved leave allocation or purchase order). Avoid duplicate state machines.

**Not every ticket has equal value.** Ticket count alone is not performance. Measure quality, complexity, actual responsibility, delivery, feedback and impact, with dependency and resource context. Accountability applies to managers and leadership as well as staff. Do not track keystrokes, screen activity, or infer employee traits from passive monitoring.

## 2. Confirmed business context and source data

### 2.1 Organisations and regions

- Parent/group: Tesseract Esports (referred to as Tesseract).
- Internal sub-organisations: **SKWAD** and **IXG**. Treat these as business units for now, not proven separate legal entities.
- Regions in supplied roster: India and Indonesia. Region is distinct from organisation, department and legal company. Employees may be allocated across units and regions.
- External organisations: clients, publishers, sponsors and vendors with separately scoped access. No actual external clients are confirmed by this brief; use synthetic test clients.
- Use one group/root organisation with an operational Tesseract workspace plus SKWAD and IXG workspaces. Do not count the group root as a fourth operating company. Additional units must be configurable.

### 2.2 Excel inputs (verified in the source workbooks)

Place these files in a private input directory such as `data/private/` (gitignored), or upload via an administrator-only import screen:

- `Tesseract Skwad IXG – Slack member list.xlsx`, sheet `Members`, 120 account rows. Columns: Name, Slack handle, Tesseract (org-int), Tesseract India, Skwad: BGMI, Skwad: support, Skwad: AI, IXG: wall/CCV, IXG: multi-audio, Skwad/IXG channels.
- `Tesseract_Organisation_Membership.xlsx`, sheets `Membership Summary` and `Account Mapping`, 120 account rows. The latter has Slack name, Slack handle, Roster name (suggested match), Department, Region, Match status, Observed membership, Tesseract org-int, Tesseract India, SKWAD BGMI, SKWAD support, SKWAD AI, IXG wall/CCV, IXG multi-audio, Primary company (confirm), Notes.

| Observed participation | Slack accounts |
|---|---:|
| Tesseract only | 90 |
| Tesseract + SKWAD | 20 |
| Tesseract + IXG | 4 |
| Tesseract + SKWAD + IXG | 6 |
| Total | 120 |

All 120 have Tesseract participation; 26 SKWAD and 10 IXG. These overlap. The mapping contains 99 suggested matches, 4 requiring identity review, 17 unmatched. Every primary company cell is blank. Three duplicate-name candidates (Daniel Lam, Donthula Laxman and Tanmay Girishankar Patil) require identity resolution; do not merge based solely on a name. These are accounts, not confirmed unique employees or headcount. Channel flags are evidence of participation only, not authorised application access, primary employer or legal employment.

Observed shared membership examples (suggested roster matches):

- All three: Gurram Anil Kumar, Naga Vamsi Villa, Yash Dasharth Pataliya, Azmeera Rajesh, Koteshwar Rao M, Donthula Laxman.
- Tesseract + SKWAD: Erra Sai Charan, Kartik Pramod Chaudhary, Pratyush Reddy Munnangi, Racharla Sai Kiran, Divij L Baldev, Chittala Rakesh, Dharmesh Chaudhari, Aniket Ajeet, Avesh Kumar, Junaid Nehal Farooqui, Shaik Shah Nawaz, Vignesh Varikolu, Biswadeep Chamling, Shashank K Patel, Tanmay Girishankar Patil, Pothureddypalli Ikyatha, Yeshwanth Kumar Ganji, Chavva Ruchitha, Deepika Devabhaktuni, Bharmavath Abhishek.
- Tesseract + IXG: Nityanand Prasad, Srujan Baradhi, Prateek Raj, Syed Nadeem Uddin.
- Use the workbook for all remaining account mappings; do not create a new list by guessing.

### 2.3 Actual departments from the supplied employee CSV in the conversation

The provided roster has 110 entries (93 India, 17 Indonesia; 17 HOD flags) across these 15 departments (not the same population as 120 Slack accounts). Preserve exact department labels and titles in staging. The source CSV fields are `Department,Name,Title,Region,HOD,Reports To`. The companion file `Tesseract_Employee_Roster.csv` transcribes the supplied roster for private staging; verify it against HR records before production import. The membership workbook does not include the complete title/HOD/manager data.

| Department | Roster rows | Flagged HOD(s) / reporting authority |
|---|---:|---|
| Content | 22 | Sayan Dasgupta |
| Engineering | 19 | Koteshwar Rao M; Gurram Anil Kumar |
| Live Production | 19 | Pratyush Reddy Munnangi; Junaid Nehal Farooqui |
| Broadcast | 9 | Agung Nugraha Ramdani (Indonesia) |
| Projects | 8 | Dharmesh Chaudhari; Racharla Sai Kiran (India); Wirianto (Indonesia) |
| Broadcast Engineering | 6 | Mohammed Irfan |
| C-Level | 6 | Executive leadership; CEO at root |
| Operations | 5 | Gopi Chetti Sai Charan Sai Teja |
| Finance | 3 | Mahendra gopal (reporting authority, not flagged HOD of Finance) |
| Finance and Operation | 3 | Oki Pradipta Setiadi (Indonesia) |
| LOPS | 3 | Dharmesh Chaudhari (reporting authority) |
| Talent | 3 | Mahendra gopal (reporting authority) |
| BD | 2 | Gowtham Chelikam (reporting authority) |
| Legal | 1 | Gowtham Chelikam (reporting authority) |
| QA | 1 | Yash Dasharth Pataliya (reporting authority) |

Leadership facts from the roster: CEO Gowtham Chelikam; direct reports include Mahendra gopal (Director of Finance & Strategy), Prateek Raj (CBO), Praveen Anne (Director of Design), Tanmay Girishankar Patil (CTO), Daniel Lam (VP and Managing Director, Indonesia). Sayan reports to Praveen; Gurram reports to Prateek; Daniel manages Agung, Wirianto and Oki. Multiple operational heads report directly to the CEO. Junaid reports to Pratyush. QA reports to an Engineering Program Manager. Some Content/Engineering employees report directly to Prateek. Network engineer Gowtham Azmeera reports to Srujan Baradhi, who reports to the CEO. Never infer reporting from title or department.

Suggested, not confirmed, teams: Content (Graphic Design, Broadcast Graphics, 3D, Motion, Video, Social Media, UI/UX); Engineering (Software, Frontend, Network, Program Management); Live Production (Broadcast Operations, Game Observing, Game Direction, XPression, Replay); Broadcast (Engineering, Production, Operations); Projects (PMO, Project Finance, Project Operations); Broadcast Engineering (Infrastructure, Technical Direction); Operations (Hospitality, Facilities, Electricals, Inventory); Finance (Accounts, Financial Management); Finance and Operation (Finance, Operations, HR); LOPS, Talent, BD, Legal, QA. Seed only in draft status until confirmed.

### 2.4 Import workflow

Stage source rows with source filename, sheet, row, raw values, checksum and import batch ID. Normalise whitespace/case for candidate matching, but retain originals. Match on verified stable employee ID or verified work email/SSO identity; use Slack handle/name only as a suggested mapping. Provide dry-run preview for creates, updates, duplicate candidates, missing managers, circular reporting, changes in region/department and conflicts. Require administrator/HR confirmation before activating memberships and accounts. Blank flags mean no recorded membership, not proof of absence. Import in two passes: identities/master entities first, reporting and memberships second. Make re-import idempotent, transactionally safe, and audit every change. Never revoke access or delete an employee solely because a new Slack export omits them. Keep unresolved accounts quarantined without business data access. Maintain effective dates on changes.

## 3. Architecture principles

Separate these independently scoped structures:

1. Group / business unit / legal company.
2. Geography: region, office, timezone, holiday calendar.
3. Functional organisation: department, team, nested sub-team; multiple heads and shared units permitted.
4. Reporting chain: employee to reporting manager, dotted-line/functional relationships, delegated approval authority.
5. Project hierarchy: client, project, phase, workstream, ticket.
6. Permissions: role, organisation, membership, project, case restrictions and record relationship.

A single employee identity can hold several memberships; each has independent effective dates, role, scope and optional allocation. One primary department/reporting relationship for HR where applicable, plus additional functional and project roles. Prevent loops in organisation/team and primary reporting trees. Model HOD as a scoped appointment, not a global boolean granting access. CEO visibility is broad operational visibility but does not override confidential case restrictions by default.

```mermaid
flowchart TD
    A[Leadership / Employee / External Client] --> B[Web UI and Client Portal]
    B --> C[Identity and Scoped Access Service]
    C --> D[TC Ticket Engine]
    D --> E[Workflow / Assignment / Approval / SLA]
    D <--> F[HR and Organisation Master]
    D <--> G[Projects and Clients]
    D <--> H[Finance / Assets / Knowledge]
    D --> I[Audit and Operational Metrics]
    I --> J[Performance and Executive Dashboard]
    J --> K[Recognition / Appraisals with Human Review]
    D --> L[Outbox / Workers / Integrations]
    E --> M[(MariaDB)]
    L --> N[(Redis / RQ)]
```

**Deployment decision:** modular monolith, single Frappe site and database for the Tesseract group initially, with logical business-unit and client isolation. Use one site/database per independent SaaS subscriber if commercialised; client workspaces inside a group are not independent SaaS tenants. If contractual/regulatory requirements demand physical client separation, revisit the deployment decision before onboarding that client. Do not assume region determines legal employer or data residency.

## 4. Frappe ecosystem: reuse vs custom

Recommended foundation (subject to Phase 0 compatibility and licensing review): Frappe Framework, Python, MariaDB, Redis/RQ, Socket.IO realtime, Frappe UI (Vue 3/TypeScript; Tailwind as appropriate), Nginx/reverse proxy, Docker/Bench. Use an internal Desk/admin UI where helpful and a custom operational UI plus external client portal. No need for Node microservices, Kubernetes or a separate database in MVP.

| Component | Reuse | Implementation decision |
|---|---|---|
| Frappe Framework | ORM, DocTypes, auth, permissions, REST/RPC, notifications, background jobs, migrations | Core foundation |
| Frappe UI | Vue components and app UI patterns | Recommended custom frontend |
| ERPNext | Company where legal status confirmed, customer/contact, projects, assets, timesheets, procurement/finance | Phase 2+ domain integration; earlier if required for HRMS |
| Frappe HR (HRMS) | Employee, reporting, onboarding, leave, shifts, attendance, appraisals, payroll | HR phase; verify ERPNext dependency and release matrix |
| Frappe Helpdesk | Support portal, teams, assignment rules, SLA, email tickets, internal notes, feedback | Optional adapter or design reference; not the universal ticket database |
| Frappe Insights | BI/reporting | Optional, later; restricted data sources |
| Tesseract Central | Multi-unit hierarchy, memberships, permission policies, universal ticket state machine, dependencies, escalations, performance evidence and executive views | Custom application |

Do not install Helpdesk merely to duplicate its ticket database. If enabled, a support ticket maps uniquely to a `TC Ticket` through a sync adapter with explicit field ownership, idempotency and conflict handling. TC is the authoritative operational state; ERPNext Tasks must not independently own the same work state. HRMS owns statutory/domain HR transactions when installed; TC owns the corresponding actionable process. Avoid reciprocal hooks creating infinite sync loops. Latest Helpdesk docs describe a Studio-based customer portal; verify its dependencies on the selected release, not just on `develop`.

Licensing: Framework/Frappe UI generally MIT, ERPNext and HRMS GPL-3.0, Helpdesk AGPL-3.0; confirm exact license files for pinned commits, including optional dependencies. Review source-distribution/network-use obligations with qualified counsel before adopting or distributing a proprietary product. Do not assume separate app packaging automatically avoids copyleft obligations. No compatibility tests or codebase inspection have been performed in preparing this handoff.

## 5. Master functional modules and scope

| ID | Module | Functions / ticket integration |
|---|---|---|
| M01 | Ticketing | Universal requests, work, assignments, approvals, SLAs, reviews and audit |
| M02 | HR | Identity, organisation, employee lifecycle, leave, attendance, skills, appraisals |
| M03 | Project Management | Portfolio, phases, milestones, workstreams, resource planning, dependencies, risk/change tickets |
| M04 | Client Management | External organisations, contacts, invitations, project access, service contracts and client approvals |
| M05 | Performance Management | Evidence-based individual/team/project reliability and quality; human review and appeals |
| M06 | Rewards & Recognition | Appreciation/nomination tickets, approval, reward ledger, policy/budget |
| M07 | Finance & Procurement | Expense, reimbursement, purchase, budget and payment requests; ERPNext posting after approval |
| M08 | Asset & Inventory | Asset register, custody, issue/return, maintenance, allocation and damage tickets |
| M09 | Knowledge Management | SOPs, versioned documentation, approved solutions, linked knowledge articles and feedback |
| M10 | Executive Dashboard | Consolidated operational, project, department and client visibility with drill-down |
| M11 | Integrations & Automation | Slack/email/Teams, webhooks, scheduled jobs, optional AI/MCP |
| M12 | System Administration | Org master, configuration, identity, audit, workflows, permissions, import/export, retention |

These modules are proposed scope, not approved detailed policy. M01 and M02 have priority. Minimal client/project reference data for M01 is not a full M03/M04 implementation.

## 6. M01 — Ticketing functional architecture (primary implementation)

### 6.1 Submodules

Ticket management; ticket type/category/form builder; manual and rule-based assignment; configurable workflows; approvals; parent-child/dependency management; deadlines/SLA; escalations; comments, mentions and files; quality/review; effort logs; recurring tickets; analytics; automation builder; audit; access and visibility.

### 6.2 Ticket taxonomy and configurable types

| Category | Examples |
|---|---|
| Work | Task, sub-task, deliverable, recurring task |
| Projects | Milestone, change request, risk, decision |
| Engineering | Bug, feature request, technical incident |
| IT support | Network, software, hardware support |
| Creative | Design, revision, content approval |
| HR | Onboarding, leave, employee request, confidential grievance |
| Finance | Payment, reimbursement, procurement, budget approval |
| Operations | Equipment, facilities, logistics |
| Client | Service request, complaint, feedback, approval |
| Performance | Appreciation, quality feedback, improvement request |
| Management / compliance | Decision, approval, escalation, audit, legal review, policy issue |

A type definition contains category, schema version, dynamic field definitions, required fields, allowed visibility, default routing, default priority, workflow version, review rules, SLA policy, notification policy and allowed roles. Use typed validated fields (text, number, date, choice, reference, attachment) and server-side schema validation. No arbitrary Python/JS in user-configured rules. Version published schemas; existing tickets keep their applicable version. Promote important filterable fields into normal indexed columns, not an unbounded JSON-only database.

### 6.3 Ticket data and participants

`TC Ticket` core fields: immutable ID/display key, subject, description, type/version, status/state version, source channel, requester, requesting org/unit, responsible org/unit, department/team, optional region/client/project/phase/workstream, accountable owner, priority, complexity, estimated effort, original commitment, current commitment, working calendar/SLA, acceptance criteria, visibility, timestamps, resolution/closure reason, record version. Capture creation, acceptance, work start, first response, submission, resolution and closure timestamps or derive from immutable events. Preserve changes, actual completion and evidence separately.

Participants: requester (submits), accountable owner (one at a time), assignees (execute), contributors, watchers, HOD, reporting manager, project manager, reviewer, approver, client reviewer. No automatic full record access merely for a watcher or management title. An unassigned ticket may have a responsible queue until owner assignment; require an owner before work starts. Ownership transfer requires reason, audit and acceptance where applicable. Queue assignment and individual assignment are separate.

Relationships: `parent_of`, `blocks`, `relates_to`, `duplicates`, `derived_from`. Enforce same group and valid visibility across links; prevent self-links and cycles for hierarchical/blocking relationships. A client must not see a hidden child title or confidential dependency. Parent closure requires mandatory children/dependencies satisfied or an explicit, authorised exception. Optional children may be marked waived with reason. Do not double count parent and child delivery in performance metrics.

### 6.4 Lifecycle and transitions

```mermaid
stateDiagram-v2
    [*] --> Draft
    Draft --> Open: submit
    Open --> Assigned: assign
    Assigned --> InProgress: accept/start
    InProgress --> Blocked: dependency
    InProgress --> OnHold: approved hold
    Blocked --> InProgress: unblock
    OnHold --> InProgress: resume
    InProgress --> Review: submit evidence
    Review --> InProgress: rework requested
    Review --> Resolved: accept / approve
    Resolved --> Closed: confirm / policy close
    Resolved --> InProgress: reopen
    Closed --> InProgress: authorised reopen
    Open --> Cancelled: authorised cancel
```

Allow configured additional states (e.g. Awaiting Customer, Awaiting Approval, Rejected, Duplicate). Keep canonical state groups for reporting. Draft is not yet actionable; Open enters queue; Assigned is pending acknowledgement; In Progress is active; Review may have staged approvals; Resolved is delivered/accepted per type; Closed is finalised. Reopening starts a new lifecycle segment while preserving prior history. Cancellation, rejection and duplicate closure have separate reasons and do not count as successful delivery.

Each transition has source/target, permitted actor, conditions, required fields, approval requirements and effects. Evaluate server-side. Apply optimistic concurrency (`expected_version`) or row locks to avoid duplicate transitions. Reject invalid transitions with structured error; write event and state update in one transaction. Notify and schedule effects only after commit, via a durable outbox. Never accept arbitrary direct status edits through generic REST or Desk routes.

### 6.5 Assignment, routing and escalation

- Manual assignment, queue triage, HOD delegation, project-based and authorised cross-organisation assignment are MVP. Later add round robin, skill-based and workload-aware suggestions. Skills and availability must be explicit data, not inferred from identity.
- Resolve candidate pool from active membership, unit/project authority, ticket visibility, shift/leave status if available. If no candidate, leave in a visible unassigned queue and notify its configured lead. Do not silently route to the CEO.
- Escalation paths use actual reporting relations and/or configured HOD, project, account and incident roles. Example: Gowtham Azmeera -> Srujan Baradhi -> Gowtham Chelikam. Restricted HR/legal cases use alternate handlers and exclude subjects of the complaint; no default escalation into the general management tree.
- Configurable triggers: unacknowledged assignment, approaching deadline, overdue, blocked dependency, SLA breach, critical incident, review overdue. Escalation is a notification/record, not an automatic reassignment unless explicit policy allows it. Suppress duplicates using `(ticket, policy version, threshold, lifecycle segment)`; retries safe, record deliveries.
- SLA: first response and resolution targets using a versioned work calendar, IANA timezone, shifts and holidays; explicit pause reasons and resume events. Deadline is a work commitment, not always an SLA. Escalation and SLA thresholds must be configurable; do not impose unapproved company-wide defaults.

### 6.6 Review, feedback and evidence

Reviewer checks acceptance criteria, attachments and resolution note. Approval steps can be sequential, parallel, quorum/all-required, or explicitly waived by policy. Enforce separation of duties where required; no silent self-approval. Reject/rework with actionable reason. External comments and internal notes have independent visibility. Client approvals and feedback appear in the operational record, but internal employee appraisals never appear in client portal. File versions, secure download and private attachment ACLs are mandatory. Maintain historical feedback corrections instead of overwriting. Use restricted handling for grievances, not ordinary feedback scoring.

### 6.7 Views and UI

Implement desktop-first responsive UI with global organisation switcher (only active authorised memberships), sidebar, search, notifications, user profile and breadcrumb. Use accessible keyboard interactions and clear status labels; avoid purely colour-coded status. Primary screens:

| Screen | Behaviour |
|---|---|
| My Work | Assigned, created, contributed, watching; due/blocked/review items |
| Ticket List | Filter by org, department, team, project, client, owner, status, priority, date, type; saved views; pagination |
| Create Ticket | Dynamic type-specific form, requester/responsible org, department/team/owner, client/project, description, deadline, criteria, visibility |
| Ticket Detail | Header, status/actions, ownership, description, child/dependencies, activity, comments, approvals, effort, SLA, evidence |
| Department Queue | Unassigned, assigned, triage, workload, escalation |
| Kanban | Status columns with permission-validated drag/drop transition |
| Approval Inbox | Pending approvals with criteria, approve/reject/rework |
| Calendar / Timeline | Due dates and dependencies; timeline/Gantt later |
| Client Tickets | Separate portal with client-visible progress, comments and approvals |
| Ticket Configuration | Types, fields, workflow versions, calendars, policies, routing rules |
| Archive | Read-only historical tickets with scoped search |

Every mutation must call real server endpoints. No fake success toast; show backend errors and retry controls. Make deep links stable. Scope search, counts, autocomplete and CSV export identically to the primary list API.

### 6.8 Example end-to-end scenario

A client requests an esports broadcast graphics package. Projects owns parent delivery; Content handles graphics/design, Engineering handles data integration, Broadcast Engineering handles infrastructure, Live Production handles playout testing, QA validates and LOPS supplies tournament requirements. Each child has independent owner, deadline, dependencies, evidence and reviewer. Project owner monitors the aggregate; external client sees approved shared milestones and deliverables only. On delivery, capture feedback and quality; attribute any delay to relevant blockers with evidence, not automatically to the last assignee.

### 6.9 Operational measurements

Use event-derived metrics, per lifecycle segment and effective assignment: acceptance latency (assignment -> acceptance), first response (submission -> first meaningful response), lead time (submission -> closure), cycle time (start -> resolution), active effort (approved work logs, not elapsed time), blocked duration (union of intervals), delivery variance (completion vs original and current approved commitment), SLA compliance, rework count/reasons, quality review, complexity and feedback. Exclude drafts/cancelled/duplicates from successful delivery counts. Separate unmeasured values from zero. No false precision in estimates. Store UTC instants and calculate business time with the ticket calendar snapshot/version.

## 7. M02 — Human Resources (second primary module)

HR is the master for verified employee identities, memberships, reporting structure and employee lifecycle. Ticketing consumes a minimum HR foundation in Phase 0; full HR screens and processes follow the Ticketing MVP.

| ID | Submodule | Functional scope |
|---|---|---|
| HR01 | Organisation | Group, operating units, legal employer, shared services |
| HR02 | Region | India, Indonesia, future offices, timezones, calendars |
| HR03 | Departments | Actual 15 departments, scoped heads, shared departments |
| HR04 | Teams | Recursive team/sub-team structure, lead appointments |
| HR05 | Employee Directory | Stable ID, contact/SSO, designation, employment status |
| HR06 | Membership | Primary and secondary organisation/unit membership with dates |
| HR07 | Reporting | Primary manager, functional reporting, delegated authority |
| HR08 | Recruitment | Job openings, applicants, interviews, hiring approvals |
| HR09 | Onboarding | Joining, induction, account/access, equipment, checklists |
| HR10 | Attendance | Shifts, attendance corrections; no surveillance-based tracking |
| HR11 | Leave | Leave types, allocations, application, approval and balance |
| HR12 | Payroll | Salary/benefits, payroll cycles and statutory processing; separate restricted access |
| HR13 | Self-service | Personal records, requests, corrections and status |
| HR14 | Skills | Explicit competencies, skill levels and certifications |
| HR15 | Training | Training requests, programmes and completion evidence |
| HR16 | Grievances | Confidential cases, independent authorised handlers and appeals |
| HR17 | Lifecycle | Transfers, promotions, changes in manager/role and employment |
| HR18 | Appraisal | Goals, evidence, manager review, employee response and review periods |
| HR19 | Policies | Versioned policy documents and acknowledgements |
| HR20 | Offboarding | Exit approvals, asset return, knowledge handover, revoke access |

### HR integration contracts

| Event | TC action | Domain result |
|---|---|---|
| Employee joining | Onboarding parent + child tickets for IT, assets, HR, manager | HR employee becomes active after prerequisites |
| Leave application | Leave approval ticket | HRMS Leave Application / balance changes only on authorised approval |
| Attendance correction | Restricted correction request | HRMS attendance update |
| Employee grievance | Confidential case ticket | Restricted case outcome; not a public performance metric |
| Salary correction | Restricted payroll request | Authorised HR/payroll correction, not raw salary in ticket |
| Promotion/transfer | Approval and change ticket | Effective-dated employee/membership/reporting change |
| Training | Request and completion ticket | Skills/training record updated |
| Review period | Appraisal workflow | Human-reviewed appraisal record |
| Exit | Offboarding master + handover/return/revocation children | Employment inactive; access revoked; historical ownership retained |

Use HRMS Employee and existing domain DocTypes rather than parallel authoritative HR records when integrated. If Phase 0 needs a temporary internal directory, use a stable TC identity key and explicit migration to the HRMS Employee link. A person can have one verified identity with multiple scoped assignments; legal employment remains distinct. Do not create separate HRMS Employee records for business-unit participation alone. Payroll and country-specific statutory rules require validation by HR/finance specialists in India and Indonesia; exclude payroll processing from MVP.

HR UI: directory/search, org tree (department view and independent reporting tree), employee profile, memberships, role/authority editor, onboarding/offboarding checklists, leave and attendance, employee self-service, grievance inbox restricted to handlers, appraisals. HR users must not automatically see all grievances, medical leave attachments, salary or unrelated personal data. Provide separate field-level policies, explicit handlers and audit access.

## 8. Remaining modules — initial functional boundaries

### M03 Project Management
- Create project against responsible organisation and optional client, assign project manager and cross-department resources; phases, milestones, deliverables, workstreams, baseline dates and scope changes.
- Project templates for recurring esports events, match operations and internal development; templates generate tickets through the ticket API, with idempotent generation and editable assignments.
- Project workspace: overview, ticket board, timeline, dependencies, workload, risk/issues, decisions, approvals and delivery history. Progress derived from accepted deliverables/weighted milestones, not simply ticket count. Archive after handover; preserve references and apply retention.
- ERPNext Projects/Tasks may provide master planning and accounting references; do not create conflicting task lifecycles.

### M04 Client Management
- Client organisation, contacts, account manager, service agreement/SLA, projects and project-specific access.
- Onboarding: authorised internal user creates client -> sets account owner and project scope -> invites verified client administrator -> administrator can invite approved contacts within that scope -> acceptance -> access review. Invitations are expiring, one-use and revocable; no open self-signup in MVP.
- Portal: submit requests/complaints, attach files, track client-visible status, comment, review/approve deliverables, receive updates and give feedback. No access to internal notes, HR records, employee scores, internal cost data or other clients. A client admin cannot grant wider access than their own delegated scope.
- Separate client membership and employee membership; allow a person to have different explicit role scopes without accidental privilege escalation. Do not automatically publish a ticket based on client/project association; publication is an explicit authorised action.

### M05 Performance Management
- Capture performance evidence from ticket events, accepted reviews, work allocations, dependencies and feedback. Compare like-for-like roles, time windows and ticket complexity; use team/project metrics where individual attribution is not valid.
- Initial illustrative dimensions (not approved policy): quality 25%, on-time delivery 20%, complexity/effort 20%, business impact 15%, feedback 10%, ownership 10%. Complexity/effort is contextual contribution, not a bonus for taking longer. Define rubrics and scale consistently; validate and calibrate with actual teams before publishing.
- Proposed aggregate for complete, comparable assessments: `score = sum(weight_i * dimension_i) / sum(weight_i)`. Dimensions are 0–100. Missing metrics remain unknown; do not silently impute or normalise away missing evidence. Show coverage, sample size and uncertainty. If insufficient evidence, show 'not enough data' rather than a score.
- Distinguish own delays from upstream dependencies, client/management approvals, unavailable equipment, approved leave, resource shortage and approved scope change. Preserve original/current deadline and reason. Attribution requires recorded evidence and human review. Split shared ownership fairly across effective assignments without double counting.
- Start with operational analytics and a review-only dashboard, not a leaderboard. Later allow scoped department/project comparison after metric validation; employee review/correction/appeal, change audit, reviewer calibration and access controls. No automatic promotion, dismissal, compensation or reward decisions based on scores. Do not use AI to make such decisions.

### M06 Rewards & Recognition
- Appreciation/nomination ticket, documented evidence, eligibility rules, review/approval, optional reward budget, approved reward ledger and employee acknowledgement. Avoid duplicate awards; support correction/reversal with audit. HR and management decide rewards, not a raw ticket count.

### M07 Finance & Procurement
- Budget/expense/reimbursement/purchase/payment request tickets, cost centre, project and business unit reference, evidence, sequential approvals and finance posting through ERPNext. Segregate requester/approver/payer authority. Financial master data remains in ERPNext or existing finance system; prevent duplicate posting through unique external reference and transactional adapter. Do not launch real financial processing until policies and legal entities confirmed.

### M08 Assets & Inventory
- Asset/serial record, stock location, custody, allocation/return, condition, maintenance, incident, replacement and event-specific resource request tickets. Track assignments to projects/employees, handover evidence and status. Integrate ERPNext assets/stock if selected; prevent double allocation and retain custody history.

### M09 Knowledge Management
- SOPs, runbooks, policies, reusable solutions and approved incident retrospectives. Version documents, tag by organisation/department/project, approve before publication, link to tickets and provide role-aware search. Respect document/attachment permissions when indexing, especially AI retrieval.

### M10 Executive Dashboard
- Group-wide and unit-specific view: active projects, open/unassigned/blocked/overdue tickets, pending decisions, SLA compliance, committed vs actual delivery, workload/capacity, quality trends, client satisfaction, cross-unit dependencies. Filter by organisation, region, department, team, project, client, ticket type and time period; drill down only to authorised records. Include trends and root-cause categories; show metric definitions and last refresh. Avoid revealing restricted records via counts or chart labels. Individual dashboards show relevant work and feedback; clients see only shared data.

### M11 Integrations & Automation
- Slack/Teams/email notifications and authorised inbound ticket creation; verified external identities, channel/project mapping, private notifications where necessary. No automatic permission from Slack membership. Signed webhooks, rate limits, deduplication, retries/backoff, delivery audit and dead-letter/replay tooling. Inbound email must not reveal private threads or create unrestricted users. Recurrence uses timezone and occurrence keys to avoid duplicate tickets.
- Optional AI: classify/summarise tickets, suggest routing, detect duplicates, surface recurring blockers, generate executive briefings and search approved knowledge. Retrieval limited to caller permissions; cite source records; human approval for sensitive actions. Treat inbound content as untrusted data. Do not send confidential HR/client data to external models without an approved policy. MCP can expose scoped read/action tools, with explicit permissions, audit and confirmation for destructive or consequential actions. AI outages must not block core workflows.

### M12 Administration
- Configuration, roles, scopes, import review, workflow/type/policy versions, calendars, notification rules, integration credentials, audit search, backup/restore, retention and system health. Restrict technical admin/service accounts; document break-glass access with reason, audit and review. UI role-switching is not security enforcement.

## 9. Data architecture and suggested DocTypes

Use Frappe DocTypes with links, appropriate unique indexes, composite indexes and server-side constraints. Standalone records for many-to-many relationships, audit and high-volume history; child tables only for bounded parent-owned configuration. Names below are proposed; avoid duplicating standard ERPNext/HRMS records.

| Entity | Essential keys / purpose |
|---|---|
| TC Organisation | ID, name, parent, type (group/business unit), legal company link, active |
| TC Region / Office | ID, country, IANA timezone, region/office hierarchy |
| TC Organisation Unit | ID, parent unit, type (department/team/sub-team), label; recursive |
| TC Unit Scope | unit, organisation, region; mapping for shared departments |
| TC Person | stable ID, Frappe User link, optional HRMS Employee link, status |
| TC Organisation Membership | person, org, primary/secondary, state, effective dates, evidence |
| TC Unit Membership | person, unit scope, allocation, role, dates |
| TC Reporting Relationship | person, manager, relationship type, scope, dates |
| TC Leadership Appointment | person, unit/org, HOD/lead role, effective dates |
| TC Delegated Authority | principal/delegate, operation, scope, validity, limits |
| TC Role Grant | person/role, org/unit/project/case scope, effective dates |
| TC External Organisation | client/vendor ID, owner, status, optional ERPNext Customer link |
| TC Client Membership / Invitation | client, contact/user, scope, status, expiry |
| TC Project / Phase / Workstream | responsible org, client, owner, dates, parent |
| TC Project Membership | project, person, role, dates, allocation |
| TC Ticket | master fields in section 6.3 |
| TC Ticket Type / Category / Template | schema, defaults, published version |
| TC Ticket Assignment | ticket, person/queue, role, start/end, acceptance |
| TC Ticket Relationship | ticket, related ticket, relation type |
| TC Workflow / Transition | versioned states, guards, actors, effects |
| TC Ticket Approval | ticket, stage, approver, state, decision and reason |
| TC Ticket Comment / Attachment | author, visibility, file reference, revision |
| TC Ticket Time Log | person, interval/duration, ticket, approval |
| TC SLA Policy / Working Calendar | target, calendar/version, pause rules |
| TC Ticket SLA Instance | ticket/lifecycle segment, start, due, pause, breach |
| TC Escalation Policy / Event | scope, rule, threshold, recipient, delivery state |
| TC Ticket Review / Feedback | reviewer/requester, rubric, evidence, revision |
| TC Ticket Event | ticket, sequence, event type, actor, timestamp, before/after, reason, correlation ID |
| TC Visibility Policy / Case Handler | confidentiality, grants, field/comment restrictions |
| TC Automation Rule / Recurrence | trigger, validated conditions, actions, version |
| TC Integration Mapping | unique source system/external ID, TC link, sync version |
| TC Outbox Event | event key, payload/reference, attempt, delivery state |
| TC Import Batch / Row | source, checksum, match, review status, result |
| TC Performance Snapshot / Reward Ledger | period, evidence references, review state, rubric version |

Suggested constraints: one verified identity per user; unique source system/external ID; no self-reporting or reporting cycles; one active primary reporting relationship per relevant employment scope; one active accountable owner per ticket; uniqueness of membership keys and effective intervals; unique event sequence per ticket; unique recurrence/escalation/outbox dedupe keys. Store revisions and audit events append-only at application level; restrict direct editing and deletion. Protect sensitive payloads; audit logs are not a reason to copy payroll or medical details.

Index ticket queries by `(responsible_org, status, due_at)`, `(owner, status, due_at)`, `(project, status)`, `(client, visibility)`; membership by `(person, org, status)`, scope grants by principal/scope; event by `(ticket, sequence)`; outbox by `(state, next_attempt_at)`. Review actual queries with EXPLAIN and migration tests. Use Frappe-supported transaction and indexing facilities, not undocumented direct DDL in requests.

## 10. Security, access and multi-client isolation

Combine RBAC (what action a role permits), ABAC (record scope/visibility) and relationship-based access (project membership, ownership, reporting). Deny by default. A grant is not valid outside its effective dates. Restricted cases override broad department/leadership visibility. No global employee access just because they are in Tesseract Slack.

| Role | Default scope |
|---|---|
| CEO / leadership | authorised group operational scope; sensitive case data restricted |
| Business-unit lead | authorised unit and assigned projects |
| HOD / team lead | scoped unit/team and authorised descendants |
| Reporting manager | permitted subordinate work, not all private records |
| Project manager | project-specific tickets and resources |
| Employee | own/assigned/shared records and queues explicitly authorised |
| Reviewer/approver | assigned review/approval scope, limited fields |
| HR / finance | relevant domain-specific scopes and field restrictions |
| Confidential case handler | explicitly assigned case only; conflict exclusions |
| Client admin/member | permitted external organisation/projects and published records |
| Auditor | read-only authorised scope |
| System administrator | infrastructure/configuration; no routine business-data browsing |

Enforce permissions in list/query hooks and document-level checks, plus mutation/action-specific validation and field/comment/attachment projection. Frappe `get_all` bypasses standard list permissions; do not use it for user-facing queries unless the same explicit scope predicate is enforced and tested. `permission_query_conditions` is not a universal guard for raw SQL, reports or custom endpoints. Use parameterised queries, escape hook fragments safely, avoid untrusted `ignore_permissions`, disable generic mutation paths for protected fields, and validate whitelisted methods. Apply same checks to exports, search, autocomplete, realtime subscriptions, notifications, email, file downloads, reporting, background jobs and AI retrieval. Client must not infer hidden ticket existence through links, counts or error details.

Authentication: verified Frappe accounts; optional Microsoft Entra ID / Google OAuth after configuration. Secure sessions, TLS, CSRF, cookie flags, MFA where supported, rate limiting and credential rotation. Membership change/offboarding must invalidate cached authorisations and relevant sessions; restrict realtime channels. Private files only, short-lived authorised download links or server-mediated access. Audit changes, permission denials and privileged operations without leaking secrets. Establish configurable retention, legal hold and data deletion policies with owners.

## 11. Backend API and implementation patterns

Prefer a typed service layer and narrow whitelisted Frappe methods, called via `/api/method/tesseract_central.api...` or a documented wrapper. Version the frontend API contract. Examples (logical operations, not existing endpoints):

| Method | Input / responsibility |
|---|---|
| `tickets.list` | filters, cursor/page, limit; scoped results |
| `tickets.get` | ticket ID; authorised projected fields |
| `tickets.create` | type, scope, title, description, criteria, idempotency key |
| `tickets.assign` | ticket, queue/owner, reason, expected version |
| `tickets.transition` | ticket, target state, reason/evidence, expected version |
| `tickets.add_comment` | ticket, text, visibility, idempotency key |
| `tickets.add_relationship` | ticket, target, relation, expected version |
| `tickets.review` / `tickets.approve` | ticket, rubric/decision, evidence, version |
| `organisation.directory` | authorised members/teams, scope filters |
| `imports.preview` / `imports.confirm` | restricted import batch and decisions |
| `clients.invite` / `clients.publish` | explicitly scoped invitations and publication |
| `analytics.summary` | authorised filter dimensions and metrics |

Use POST for mutations, authenticated GET/read or equivalent RPC for reads. Structured errors: validation, unauthorised/not found, invalid transition, conflict (stale version), rate limit, temporary integration failure. Never trust actor, role or scope grants from request payload; derive actor from verified session. Cap page sizes, input size, upload size and bulk operations. Use sanitised rich text, safe file validation and malware scanning where available.

Suggested transaction pseudocode:

```python
# Conceptual; implement using selected Frappe version's supported APIs.
def transition(ticket_id, target, expected_version, reason, request_key):
    actor = authenticated_actor()
    with transaction_and_ticket_lock(ticket_id):
        ticket = load_ticket(ticket_id)
        require_permission(actor, 'transition', ticket)
        prior = find_authorised_idempotent_result(actor, request_key)
        if prior:
            return prior
        require_version(ticket, expected_version)
        validate_transition(ticket.workflow_version, actor, ticket, target, reason)
        validate_dependencies_and_approval_requirements(ticket, target)
        update_state_and_version(ticket, target)
        append_ticket_event(ticket, actor, reason)
        write_outbox_event(ticket, request_key)
        save_idempotency_result(actor, request_key, ticket)
    # Workers process outbox after commit; no external calls inside the lock.
    return authorised_projection(ticket, actor)
```

Use deterministic rule evaluation, transactionally consistent events, idempotent workers and retry-safe adapters. Frappe scheduler and RQ queues for SLA, reminders, email, recurrence, analytics and integrations. Separate short request work from background processing; Redis is not the authoritative database. Publish realtime messages only to permission-scoped channels; refresh authoritative state after reconnect. Cache scoped aggregates with permission/version keys, not a global cached result shared across clients.

## 12. Repository and infrastructure layout

Follow actual Frappe generated app structure; adapt this conceptual layout to the scaffold, not the reverse.

```text
tesseract-central/
  apps/tesseract_central/       # Frappe custom app (or separate app repo)
    tesseract_central/
      hooks.py
      patches.txt
      api/
      organisation/
      identity/
      ticketing/
      workflows/
      permissions/
      clients/
      projects/
      hr_adapters/
      metrics/
      integrations/
      tests/
  frontend/                    # Vue 3 + TypeScript + Frappe UI
    src/features/{tickets,organisation,hr,clients,projects,admin}/
    src/shared/{api,components,auth,permissions}/
  infrastructure/              # pinned Docker/Bench config, dev/staging/prod
  docs/{adr,architecture,api,security,runbooks}/
  data/private/                # gitignored imports; never public
  .env.example                 # placeholders only
  README.md
```

Start with official Frappe Docker development setup or Linux/WSL2 Bench for Windows; prefer official container configuration, compatible DB/Redis and workers/scheduler/realtime. Pin images and dependency versions. Development uses synthetic data, staging mirrors configuration with anonymised data, production separate credentials and volumes. Nginx/TLS; persistent DB and private storage; encrypted backups with restore tests. Keep queue/job status, request correlation IDs, audit logs, slow query metrics, worker failures and alerting. Prometheus/Grafana/Sentry optional after foundation, with sensitive-data redaction. CI: lint/typecheck, backend tests, frontend tests/build, integration/security tests, migration smoke test, dependency/license checks. No production deployment until acceptance.

## 13. Build order and acceptance gates

### Phase 0 — Foundation and discovery
- Inspect existing repo; write ADR-001 stack/version/license, ADR-002 organisation model, ADR-003 permission/isolation, ADR-004 source-of-truth/integration strategy.
- Create reproducible local environment, custom Frappe app, frontend shell, migration/test harness, synthetic fixture organisations (Tesseract, SKWAD, IXG), actual department labels, test clients.
- Build minimal identity, organisation membership, reporting, role grants, project/client references, Excel import preview and quarantine. No verified primary employer inferred from Excel.
- Gate: clean install succeeds; synthetic users log in; organisation switcher scopes results; import preview matches source totals; cross-client/organisation negative permission tests pass.

### Phase 1 — Ticketing MVP (first primary module)
- Slice 1: create a Task/Support/Incident ticket -> queue/owner assignment -> acceptance -> work -> review -> resolve/close; ticket list/detail, audit timeline, server permissions, notifications.
- Slice 2: parent-child/dependencies, deadline revision, blocked reason, approval inbox, reviewer/rework, secure attachments and comments, cross-unit assignments.
- Slice 3: versioned ticket type/workflow configuration, SLA/working calendar, escalations, basic analytics, recurring tickets if needed, minimal client-facing portal for authorised requests.
- Gate: end-to-end workflow works from UI to DB; invalid transition denied; restricted records never leak; concurrency/idempotency tests pass; event and metrics reconcile. Actual employee import remains gated on HR confirmation.

### Phase 2 — HR (second primary module)
- Finalise HRMS/ERPNext integration, employee directory and reporting, team/organisation memberships, employee onboarding, transfers, offboarding, self-service, leave and restricted grievances.
- Implement attendance/skills/training/appraisal workflows in further HR slices. Payroll remains optional and restricted pending legal/payroll policy validation.
- Gate: HR change updates effective membership correctly, historical tickets remain attributable, offboarding revokes access, leave approval creates exactly one domain transaction, confidential cases isolated.

### Phase 3 — Project and client management
- Full projects, phases/workstreams, resource allocations, client onboarding, scoped portal and approval flows, archive, contract/SLA references.
- Gate: external client A cannot read client B or internal notes; cross-unit collaboration only via explicit grants; project roll-up matches accepted work.

### Phase 4 — Performance, executive dashboard, rewards
- Metrics and drill-down from ticket events; calibration; human-reviewed assessments, evidence and appeals. Rewards only after approved policy.
- Gate: externally caused delays separated, unknown values not zeroed, no double counting, metric definitions visible, restricted aggregate counts safe.

### Phase 5 — Finance, assets, knowledge, integrations
- Controlled ERPNext domain adapters; procurement/expense, inventory, knowledge, Slack/email/Teams, optional AI/MCP.
- Gate: duplicate events do not post duplicate records, domain transaction reconciliation, access and retry testing.

### Phase 6 — Operational hardening
- Load tests with synthetic fixtures, backup/restore, disaster recovery, audit retention, security review, accessibility, staging pilot and user acceptance. No production release until owners approve policies and permissions.

## 14. Minimum test matrix / definition of done

| Test | Expected result |
|---|---|
| Shared employee with explicit SKWAD + IXG grants | One identity, switch authorised unit scopes |
| Slack-only membership or unresolved identity | No business record access |
| Department differs from manager department | Escalation follows actual configured relationship |
| Multiple HODs in one department | Scope-based routing, not accidental global access |
| External client accesses guessed ticket ID or search | Denied without data leakage |
| Client reads internal comment/file/report | Denied across all channels |
| Confidential grievance involving manager | Manager excluded unless independently authorised and no conflict |
| Invalid state or self-approval | Denied, state unchanged |
| Concurrent transitions | One valid commit; stale request receives conflict |
| Repeated create/webhook/worker execution | Exactly one business result |
| Parent ticket with unresolved mandatory child | Closure blocked unless authorised exception |
| Dependency/reporting loop | Rejected |
| Approved deadline change | Original preserved, event and reason visible |
| Client waiting/blocked pause | SLA and delay attribution follow configured calendar/policy |
| Employee transfer/offboarding | New access enforced, historical records preserved |
| Re-import same workbook | No duplicate identities/memberships; unresolved rows remain reviewed |
| Backup and migration | Reproducible restore and upgrade in non-production |

Definition of done per feature: migrated schema, documented contracts, permission and negative tests, real UI/backend workflow, error/empty/loading states, audit, automated tests passing, no secret/PII in fixtures, deployment/setup documentation and status updated. Accessibility includes keyboard navigation and labels. Measure baseline performance in staging; set final latency/concurrency SLOs after actual workload discovery rather than inventing capacity requirements.

## 15. Decisions not yet confirmed / blockers

- SKWAD/IXG legal status, primary company/employer assignments, duplicate Slack identities and 17 unmatched accounts; HR must verify.
- Use the companion `Tesseract_Employee_Roster.csv` with the workbooks; the Excel mapping does not contain all designation, manager and HOD fields. HR verification remains required.
- Proposed team/sub-team grouping, multiple HOD scopes, delegated authority, approval levels, working calendars, leave and escalation thresholds need management approval.
- Existing repository, technology versions, deployment environment, SSO provider and actual client/project/service agreements not inspected/confirmed.
- Exact compatible Frappe releases, license obligations and integration feasibility must be validated in Phase 0.
- Performance score weights, appraisal methodology, reward budgets, privacy/retention policies and payroll country-specific requirements are proposals or unknown, not approved policies.
- No code implementation, production data import or live security tests were performed while drafting this specification.

These decisions do not block the synthetic-data foundation and basic Ticketing MVP. Keep uncertain capabilities configurable and gated rather than guessing company policy.

## 16. Reference material

Source of business requirements: the Tesseract Central conversation (Everything-as-a-Ticket, internal/external onboarding, actual department CSV, SKWAD/IXG membership, Ticketing-first then HR), and the two Excel files described in section 2. The design details in this handoff are implementation recommendations, not claims that these features already exist.

Official technical references reviewed on 2026-11-25; use pinned release documentation during implementation:

- Frappe Framework: https://github.com/frappe/frappe
- Frappe developer APIs: https://docs.frappe.io/framework/user/en/api
- Database API and transaction model: https://docs.frappe.io/framework/user/en/api/database
- Security practices: https://docs.frappe.io/framework-git/security/security-best-practices
- Background jobs: https://docs.frappe.io/framework/user/en/api/background_jobs
- Frappe UI: https://github.com/frappe/frappe-ui
- Official Docker environment: https://github.com/frappe/frappe_docker
- ERPNext: https://github.com/frappe/erpnext
- HRMS: https://github.com/frappe/hrms
- HRMS installation/dependencies: https://github.com/frappe/hrms/blob/develop/README.md
- Helpdesk: https://github.com/frappe/helpdesk
- Helpdesk setup and teams: https://docs.frappe.io/helpdesk/your-first-steps-with-frappe-helpdesk
- Customer portal: https://docs.frappe.io/helpdesk/understanding-the-customer-portal
- Helpdesk SLA: https://docs.frappe.io/helpdesk/service-level-agreement
- Frappe Insights: https://github.com/frappe/insights

## 17. First Claude Code execution request

> Read this handoff and inspect the existing project. Document the current state and selected versions in ADRs. Build Phase 0 and the first Ticketing vertical slice using synthetic fixtures for Tesseract, SKWAD and IXG, with a verified identity model, scoped access, the real department labels, a TC Ticket DocType and a working create/assign/accept/review/close flow. Implement audit events and negative permission tests first-class. Use the supplied Excel and roster only for staging/import previews, not active permissions. Reuse Frappe capabilities without upstream forks or duplicate lifecycle ownership. Update implementation status and README with reproducible commands, tested features and known blockers. Do not start full HR, payroll, rewards or AI until the Ticketing foundation passes acceptance.
