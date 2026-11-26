# Tesseract Central — project tracker

Source of scope: `Tesseract_Central_Claude_Handoff.md` §5 (modules), §13 (phases and gates), §15 (open decisions).
Detail for what is built lives in `docs/IMPLEMENTATION_STATUS.md`; this file is the whole-project view. Update both together.
Status words: **Done** (built and tested) · **Partial** · **Not started** · **Blocked** (waiting on a decision) · **Optional** (not required for the gate).
Proposed product name for the family (from the branding note, not yet applied in code): *Tesseract One (T1)*, modules shown in the last column.

## Modules

| ID | Module | Phase | Status | What exists | Main gaps | Proposed T1 name |
|---|---|---|---|---|---|---|
| M01 | Ticketing | 1 | **Partial — core done** | Slices 1–3: lifecycle, assignment, approvals, parent/child and blockers, comments, secure attachments, versioned workflows and types, SLAs and working calendars, escalations, client portal, audit, outbox; Vue UI; 187 backend tests | Recurring tickets, analytics dashboards, automation builder, time logs, review rubric, saved views, calendar/timeline, archive, realtime, sequential/quorum approvals, config UI for calendars/SLA/escalation/types | T1 Tickets |
| M02 | HR | 2 | **Not started** | Identity and membership groundwork from Phase 0 | HRMS/ERPNext decision, directory, onboarding/transfer/offboarding, leave, attendance, skills, appraisals, restricted grievances | T1 People |
| M03 | Project Management | 3 | **Not started** (minimal project references exist) | Project reference data used by tickets | Portfolio, phases, workstreams, resource planning, roll-ups | T1 Projects |
| M04 | Client Management | 3 | **Partial** | Client/project references, client memberships, scoped portal for requests | Onboarding, invitations, contracts and service agreements, full client approvals | T1 Clients |
| M05 | Performance Management | 4 | **Not started** | Event stream and per-ticket metrics (inputs only) | Scores, calibration, human review, appeals; weights not approved | T1 Performance |
| M06 | Rewards & Recognition | 4 | **Blocked** | – | Needs approved reward policy and budgets | T1 Rewards |
| M07 | Finance & Procurement | 5 | **Not started** | – | Expense/purchase/payment tickets, ERPNext posting | T1 Finance |
| M08 | Asset & Inventory | 5 | **Not started** | – | Register, custody, maintenance | T1 Assets |
| M09 | Knowledge Management | 5 | **Not started** | – | SOPs, versioned articles, linked solutions | (no name yet) |
| M10 | Executive Dashboard | 4 | **Not started** | – | Cross-module drill-down | T1 Insights |
| M11 | Integrations & Automation | 5 | **Not started** | Outbox and event model ready for delivery adapters | Slack/email/Teams, webhooks, optional AI/MCP | T1 Automations |
| M12 | System Administration | 0–6 | **Partial** | Org model, import preview/quarantine, roles, TC Settings with in-app Settings screen, audit, retention job, branding | Import UI, administrator break-glass procedure, workflow/permission editors, backup/restore runbook | (no name yet) |

## Phases and gates (handoff §13)

| Phase | Scope | State | Gate |
|---|---|---|---|
| 0 Foundation | Environment, app, org model, identity, import preview, fixtures | **Done** | Met: clean install, synthetic login, org scoping, negative isolation tests |
| 1 Ticketing MVP | Slices 1–3 | **Core done**; remaining items above | Met for lifecycle, invalid-transition denial, restricted-record isolation, concurrency/idempotency, metrics reconcile. Scheduler jobs only exercised by direct calls (scheduler disabled on dev) |
| 2 HR | Directory, lifecycle, leave | **Not started** | Needs HRMS/ERPNext decision and HR-verified data |
| 3 Projects and clients | Full projects, client onboarding | **Not started** | – |
| 4 Performance, dashboard, rewards | Metrics, human-reviewed assessments | **Not started** | Needs approved methodology |
| 5 Finance, assets, knowledge, integrations | ERPNext adapters, Slack/email | **Not started** | – |
| 6 Hardening | Load, backup/restore, DR, security review, accessibility, pilot | **Not started** | Owner approval of policies |

## Cross-cutting work

| Item | State |
|---|---|
| Design system | **Done** — "T - Design Workspace" (ADR-009), light + dark; derived values need design sign-off |
| White-labelling | **Done** — login, desk splash/title/logo/favicon, help menu, footer; "Built on Frappe" HTML comment and licence notices intentionally kept |
| Logo | Official lockup from the design file in use; a separate T1 mark was explored and set aside |
| Product rename to Tesseract One / T1 | **Not applied** — name and module labels proposed only |
| Branded sign-in page | **Done** (`/tc-login`); two-step verification and password reset still use Frappe's page |
| Web-font licence (Transducer) | **Open** — loaded from installed fonts, not bundled |
| Test coverage | 187 backend + 6 frontend tests; no load test, backup/restore drill or accessibility audit yet |

## Open decisions (handoff §15 — none block the synthetic MVP)

- SKWAD / IXG legal status and primary employers; duplicate Slack identities and 17 unmatched accounts.
- Companion roster CSV and Slack member list not in the repository; HR verification required.
- Team groupings, multiple-HOD scopes, delegation and approval levels, working calendars, leave and escalation thresholds.
- SSO provider; retention and privacy policy; payroll country rules.
- HRMS vs. custom HR (ADR needed for the TC Person ↔ HRMS Employee link).
- Performance weights, appraisal method, reward budgets.
- Web-font licence for Transducer; final product name (Tesseract Central vs Tesseract One).

## Suggested next steps (not started, no commitment)

1. Finish M01: recurring tickets, analytics, config UI for SLA/escalation/types.
2. Decide the HR route (HRMS vs custom) and write the ADR before any M02 work.
3. Phase 6 items that are cheap now: backup/restore drill, concurrent load run, administrator break-glass procedure.
4. Apply the Tesseract One / T1 naming once confirmed.
