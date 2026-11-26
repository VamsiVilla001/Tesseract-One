# Architecture review with Jev and Laya — 2026-11-26

Request: `arch_review_request.json` · Raw answers: `arch_review_request_answers.json` · Models: Jev `jev-1.14.0` (cloud), Laya `laya-rl-agent` / `english` (local, port 8001 because 8000 is the dev server).

## What this review is — and is not
Jev and Laya are evaluators: they read a set of **facts** and answer one question each with a probability. They did not read the code. The facts were written from the measured state of the build (tests, benchmark, concurrency check) and the "not built" list. So this is a consistency check of *architecture-as-measured versus the handoff*, not an independent code audit. Only architecture facts were sent to the cloud model: no employee names, workbook content or credentials.

## Did the reviewers discriminate? (controls)
Four questions had a known answer of **no** (SLA built? attachments built? portal complete? production-ready?).

| Control | Jev | Laya |
|---|---:|---:|
| SLA implemented | 0.01 | 0.44 |
| Attachments implemented | 0.02 | 0.54 |
| Client portal complete | 0.01 | 0.63 |
| Ready for production today | 0.05 | 0.80 |

**Jev discriminates; Laya does not.** Laya answered 0.73–0.83 to almost everything, including "ready for production" (0.80). Its scores are reported but carry no weight here, consistent with its record on earlier fact reviews.

## Requirement-by-requirement (Jev yes-probability; Laya in brackets)
| Handoff requirement | Jev | (Laya) |
|---|---:|---:|
| R1 Modular monolith, logical isolation | 0.95 | (0.78) |
| R2 Deny by default; unverified identities get nothing | 0.91 | (0.79) |
| R3 One scope definition everywhere | 0.94 | (0.80) |
| R4 Changes only through validated transitions | 0.90 | (0.79) |
| R5 Concurrency: one commit, stale gets conflict | 0.96 | (0.78) |
| R6 Idempotency | 0.94 | (0.77) |
| R7 State + event + outbox in one transaction | 0.95 | (0.80) |
| R8 Configuration as data, immutable versions | 0.93 | (0.79) |
| R9 Client isolation | 0.88 | (0.77) |
| R10 Confidential cases | 0.89 | (0.76) |
| R11 Import stages/previews only | 0.96 | (0.73) |
| R15 Reuse Frappe, no forks, HRMS/ERPNext own their domains | **0.77** | (0.79) |
| R16 Indexes reviewed against real queries | **0.78** | (0.76) |
| R17 Event-derived metrics, null not zero | 0.93 | (0.77) |
| R18 Separation of duties | 0.89 | (0.76) |
| R19 Parent/child closure, waivers, loops | 0.95 | (0.75) |
| R20 Effective dating, immediate effect, history kept | **0.84** | (0.76) |
| Foundation sound to keep building on without restructuring | 0.85 | (0.83) |

Judgement calls (each asked twice with the options in reversed order; Jev gave the same answer both times):
- **Fit:** "appropriate — complexity matches requirements and scale" 0.97 / 0.97 (under-engineered 0.01, over-engineered 0.02).
- **Top risk before any pilot with real data:** the framework's **Administrator account bypassing the ticket permission hooks** — 0.97 and 0.86 (second: no load / backup-restore tests, 0.13).
- **Build next:** finish Ticketing Slice 3 — 0.95 (HR now 0.03, hardening first 0.02).

## Architect's reading
Agreeing with Jev, and where I weigh things differently:
1. **Keep the architecture.** No requirement scored below 0.77 and the controls behaved, so the "appropriate" verdict is credible. I agree.
2. **Administrator bypass is the top risk — agreed, and it is cheap to close procedurally:** disable interactive login for `Administrator`, give humans named accounts, record break-glass use with reason, and review the audit trail. A technical block is not possible inside a Frappe app; this is an operating procedure plus monitoring (M12).
3. **The three lowest scores are real and honest:**
   - **R15 (0.77):** reuse is unproven because HRMS/ERPNext are not installed yet. The `TC Person` → HRMS Employee migration is the largest integration risk and grows with every feature that references a person. Decide the link strategy before HR starts.
   - **R16 (0.78):** indexes were reviewed with EXPLAIN at 500k tickets, single user only. Concurrent load is unmeasured.
   - **R20 (0.84):** effective dating and immediate access changes are tested; "historical tickets remain attributable after transfer/offboarding" is only partly tested (events keep the actor; there is no dedicated transfer scenario test yet).
4. **Where I differ from Jev's "Slice 3 next" (0.95):** I would put two small items *before* Slice 3 feature work, because they get more expensive later: a backup-and-restore drill, and a concurrent load run. Both are days, not weeks. Then Slice 3 in this order: attachments (security-sensitive, blocks review evidence) → SLA/calendars (schema already designed in ADR-007) → escalations → client portal write flows.
5. **Not judged by this review:** code quality, UI/UX, and anything not in the facts. Laya contributed no usable signal.

## Actions proposed (none started)
| # | Action | Why |
|---|---|---|
| 1 | Break-glass procedure + disable Administrator interactive login in non-dev sites | top risk (Jev 0.97) |
| 2 | Backup/restore drill and a concurrent-user load run | R16, production readiness |
| 3 | Transfer/offboarding attribution test scenario | R20 |
| 4 | Decide `TC Person` ↔ HRMS Employee link strategy (ADR) | R15 |
| 5 | Ticketing Slice 3: attachments → SLA/calendars → escalations → portal write flows | handoff order |
