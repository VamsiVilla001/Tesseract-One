# ADR-008 — Configuration over code

Status: Accepted (2026-11-26). Trigger: "do not hard-code anything; make everything configurable".

## What is configuration now
| Area | Where it is configured |
|---|---|
| Organisations, regions, departments/teams, people, memberships, reporting, appointments, delegations, grants, clients, projects | their own records (never in code) |
| Workflows: states, transitions, who may act, guards, effects | `TC Workflow` versions |
| Ticket types and their fields | `TC Ticket Type` / `TC Ticket Type Version` |
| **Priorities** (names, order, default) | `TC Priority` (new; was a fixed list) |
| Working calendars, SLA targets and pause states, escalation triggers/thresholds/recipients | `TC Working Calendar`, `TC SLA Policy`, `TC Escalation Policy` |
| **Allowed upload types, upload size** | `TC Settings` (new) |
| **List count cap, page sizes, export size, input length limits** | `TC Settings` |
| **Retention of technical records, background job batch sizes, delivery attempts** | `TC Settings` |
| **Rate limits per API bucket** | `TC Settings` → rate limit table |
| **Workbook import profile** (sheet names, column roles, match-status mapping, truthy values) and size limits | `TC Settings` |
| Database buffer pool, passwords | environment / compose variables |

Shipped defaults live in `seed/baseline/*.json` (data files). On install they are copied into the editable records; an empty setting falls back to the baseline file. Client-portal decisions and the "submitted" metric are now derived from workflow *effects* and *state groups*, not from action names.

## What deliberately stays in code, and why
These are the vocabulary the code itself implements; making them free text would not add behaviour, only ways to break it:
- **Capability roles** (`TC User`, `TC Ticket Manager`, ...): each name maps to permission logic. *Who* holds them and over *what scope* is data.
- **Enumerations with behaviour behind them**: canonical state groups (required by the handoff for reporting), visibility levels, workflow actor kinds and effects, escalation triggers and recipient kinds, custom field types, relationship types. New values need new code; existing ones are selected per record.
- **Safety floors that configuration must not lower**: executable/HTML/SVG uploads are refused whatever the allow-list says; published versions are immutable; tickets change only through the service.
- **Schema facts**: column widths (subject 240), index definitions, DocType structure.

## Settings screen (built)
`Settings` in the app (visible to TC Ticket Configurator and TC Org Admin only; `api/settings.py`): one tab per area plus Priorities. Behaviour: shows the shipped default next to any changed value with a per-field Reset; saves are optimistic-locked (`expected_modified`, a stale save is a conflict), validated by the DocType (including the file-type safety floor), audited with before/after, and effective immediately. Priorities can be added, reordered and (de)activated but not renamed or deleted, and exactly one active default is always kept. Calendars, SLA, escalation and ticket types/workflows are still edited in the Desk.
