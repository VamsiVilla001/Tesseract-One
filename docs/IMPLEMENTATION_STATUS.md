# Implementation status

Last updated: 2026-11-26 · Verified on: Frappe v15.128.0, MariaDB 11.8, Python 3.12, Node 22 (Docker Desktop, Windows 10). Synthetic data only.

## Test evidence
| Suite | Result |
|---|---|
| Backend (`./tc.ps1 test`) | **187 tests pass** (settings API 8, configuration 11, lifecycle 28, visibility matrix 22, org/identity 28, dependencies 11, workflow config 8, portal isolation 13, import 13, hardening 9, Slice 3: business time 5, SLA 9, escalation 6, attachments 6, portal write 9) |
| Scale benchmark (ADR-007, 500k synthetic tickets) | list ~90–150 ms, My Work ~45–90 ms, search ~5–10 ms, document check 0.5 ms after index/query/cache hardening |
| Real concurrency (`tests/concurrency_check.py`, parallel connections) | pass: 3 racing same-version assigns → 1 commit + 2 conflicts; 4 racing creates with one `request_key` → 1 ticket |
| Frontend | `vue-tsc` typecheck + Vite build pass; 6 Vitest unit tests (API client, theme) pass; light and dark themes verified in the browser |
| Jev + Laya architecture review (`docs/reviews/ARCH-REVIEW-2026-11-26.md`) | Jev: all built requirements 0.77–0.96, controls 0.01–0.05, fit "appropriate" 0.97, top risk Administrator bypass. Laya did not discriminate on controls (no weight) |
| Slice 3 live HTTP smoke (`infrastructure/dev/smoke_slice3.sh`) | client creates request and comments (200); client on internal API 403; internal + external upload; executable upload 417; client downloads external 200, internal 404; other client 404 on file and ticket; unrelated employee 404 |
| Live HTTP smoke | login, `my_context`, structured `not_found`/`conflict` JSON errors, GET on mutation → 403, REST PUT on ticket → 403, anonymous → 403 |
| Browser (built-in) | SPA loads, My Work, Department Queue, Ticket Detail render with real data; Assign via UI succeeded (server status → assigned) |
| Source workbook (in-memory analysis, nothing persisted) | 120 accounts; 90/20/4/6 membership split; 26 SKWAD, 10 IXG; 99 suggested / 4 review / 17 unmatched; 3 duplicate names; primary company blank 120/120; no column mismatches — **matches handoff §2.2** |

## Phase 0 — Foundation
| Item | State |
|---|---|
| ADR-001…008, README, reproducible `tc.ps1` | done |
| Pinned local environment, custom app, migrations, test harness | done (tested) |
| Org model, regions, units/scopes, identity, memberships, reporting, appointments, delegations, role grants | done (tested) |
| Client / project references (minimal) | done (tested) |
| Synthetic fixtures: Tesseract/SKWAD/IXG, 15 real department labels (Draft), clients, projects | done |
| Excel import: stage → preview → confirm (unverified people + proposed memberships, quarantine, idempotent) | done (tested on synthetic workbooks; real file analysed in memory only). API in `api/imports.py`; **no import UI yet** |
| Gate: clean install, synthetic login, org switcher scoping, cross-client/org negative tests | **met** |

## M01 Ticketing
| Slice | State |
|---|---|
| 1: create → assign → accept → work → review → resolve → close; list/detail; audit timeline; server permissions; in-app notifications (outbox) | done (tested, UI verified) |
| 2: parent/child, dependencies, waivers, deadline revision, blocked, approvals (parallel all-required), rework, participants/exclusions, cross-unit assignment, comments, **secure attachments with versions** | done (tested) |
| 3: versioned types/workflows; **working calendars + SLA** (business time, pinned versions, pause/resume, breach sweep); **escalation policies** (4 triggers, 5 recipient kinds, dedupe, never reassign, suppressed when recipient lacks access); **client portal** (raise request, comment, review/approve, download external files) with UI | done (tested, live-checked). **Not built:** config UI for calendars/SLA/escalation/types (Desk only), recurring tickets, analytics dashboards beyond per-ticket metrics, automation builder |
| Time logs, review rubric/feedback, saved views, calendar/timeline, archive screen, realtime | not built |

## Known gaps / risks
- MariaDB 11.8 is untested by Frappe v15 upstream (warning); works in all checks.
- `Administrator` bypasses TC hooks (Frappe behaviour); needs break-glass procedure + audit review (M12).
- Sequential/quorum approvals, delegated assign/approve UI, case-handler admin UI not built.
- No SLA or escalation policy is seeded: none applies until an administrator publishes one (no company defaults are imposed). SLA is not yet shown in the client portal.
- Attachments: no malware scanning (none available in the stack); type allow-list, content sniffing and a 10 MB cap only. SVG and HTML are refused.
- Scheduler jobs (SLA sweep, escalations, outbox) were exercised by tests calling them directly; the Frappe scheduler itself is disabled on the dev sites.
- Notification delivery is in-app only; email/Slack are M11.
- Benchmark covers 500k tickets single-user; concurrent load and 1M+ not measured (ADR-007).
- UI uses the "T - Design Workspace" Figma system (ADR-009): header, buttons, fields, cards, breadcrumbs and light+dark modes come from the file; tables, chips, board and muted greys are derived. Transducer needs a web-font licence decision (ADR-006).
- No load test, backup/restore test or accessibility audit yet (Phase 6).

## Decisions required (handoff §15 — unchanged, none block the synthetic MVP)
SKWAD/IXG legal status and primary employers; resolution of duplicate Slack identities and 17 unmatched accounts; the companion `Tesseract_Employee_Roster.csv` and the Slack member-list workbook were **not present** in the repository (only `Tesseract_Organisation_Membership.xlsx`); team groupings, multiple-HOD scopes, delegation/approval levels, calendars/thresholds; SSO provider; retention/privacy policy.
