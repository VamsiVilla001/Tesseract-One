# ADR-007 — Architecture review, scale benchmark and hardening

Status: Accepted (2026-11-26). Scope: review of the Phase 0 / Ticketing architecture against the handoff before Slice 3.

## Verdict
The handoff architecture (modular monolith, one Frappe site, logical isolation, service-layer-only writes, event + outbox, data-driven workflow) stands. No structural change is needed. The review found index, query-shape, cache, retention and schema-typing weaknesses; all are fixed below. A materialised per-ticket access table is **not** needed at the measured scale.

## Benchmark (synthetic, `tests/benchmark.py`, site `bench.localhost`)
500,000 tickets, 375k assignments, 21 active people (far denser per person than reality). Median of 5 runs, ms.

| Query | 100k before | 500k before | 500k after |
|---|---:|---:|---:|
| List page 1 + count (typical user) | 170–370 | 100–1500 (noisy) | **~90–150** |
| Reporting-manager list | 370 | 600–740 | **~115** |
| My Work ("mine") | 500–800 | 1100–4400 | **~45–90** |
| Search | 450–800 | — | **~5–10** |
| Document-level check | 0.5 | 0.5 | 0.5 |

What changed:
1. **Capped counts** — `count(*)` over the visible set was O(visible rows). Now exact up to 1000, then flagged `total_capped` ("1000+").
2. **Indexes follow the queries** — the handoff's `(…, status, due_at)` indexes were unused because lists filter on canonical `state_group`. Replaced by `(responsible_org|accountable_owner, state_group, current_due_at)`, `(requester|requesting_org|project, state_group)`; added missing access-path indexes (approver/state, person/state on appointments, project/client memberships, delegations, relationships, participants). Obsolete indexes are dropped on migrate. One ticket query went from 1.0 s to 17 ms on index change alone.
3. **Query shape** — "mine" is a pure index range scan for owner-only people; the reporting-line clause uses a non-correlated subquery the optimiser can materialise.
4. **Search** — leading-wildcard `LIKE` replaced by InnoDB FULLTEXT on subject (word search, prefix on the last word; display-key lookup; bounded `LIKE` only for <3-char terms). Note: FULLTEXT sees only committed rows.
5. **InnoDB buffer pool** — the 128 MB default made a 559 MB database I/O-bound (the "before 500k" noise). Dev compose now sets `--innodb-buffer-pool-size` (default 2G, `TC_DB_BUFFER_POOL`). Production must size it to the working set.

Not measured: 1M+ tickets, concurrent load, realistic per-person distribution. Re-run the benchmark before any pilot; if list latency exceeds the agreed SLO, the next step is a materialised `ticket → principal key` access table.

## Other hardening
- **Access cache**: key is versioned (`tc_access_ctx:v2`), non-`AccessContext` entries are treated as misses (safe across deploys); person-scoped changes invalidate only that person, structural/reporting/delegation changes invalidate everyone.
- **Retention** (`tc_admin/retention.py`, daily, bounded batches): idempotency records expire after 7 days; delivered outbox rows after 30 days, dead after 180 (`tc_retention` in site config). Tickets, events and audit are never purged — policy is an open business decision.
- **Schema audit** (all 35 DocTypes): no duplicate/reserved field names, all link targets valid, every non-child DocType has naming, permissions and a controller. Fixed: `TC Role Grant.case_ticket` and `TC Organisation Membership.source_row` are now real Links (framework-enforced existence); unused `TC Idempotency Record.ticket` removed, `expires_at` added.
- **Known framework limits (accepted)**: Frappe Links are not database foreign keys; membership-overlap rules are application-level (admin-only writes). Mitigated by unique keys on every race-prone invariant (owner slot, event sequence, idempotency key, scope key, participant/relationship keys).
- **MariaDB**: Frappe v15 prints the same "untested above 10.8" warning for 10.11 and 11.8, and the bundled client needs TLS configuration for 10.11. Decision: stay on **11.8** (what official `frappe_docker` ships); all tests, concurrency and benchmark pass on it.

## SLA / working-calendar schema (design only — to build in Slice 3)
Designed now so later data needs no migration of existing tickets beyond nullable columns:
- `TC Working Calendar` (code, **version**, IANA timezone, weekly working intervals child table, holidays child table, Published/immutable like workflows).
- `TC SLA Policy` (code, version, first-response and resolution targets in business minutes, pause state-groups e.g. Blocked/On Hold/awaiting client, scope: ticket type/priority/org).
- On `TC Ticket`: `sla_policy`, `calendar` (pinned versions, set at submit; nullable) — a snapshot, so calendar edits never rewrite history.
- `TC Ticket SLA Instance` per (ticket, lifecycle segment, metric): `started_at`, `due_at`, `paused_seconds`, `pause_started_at`, `breached_at`, `met_at`; unique (ticket, segment, metric). Updated by the service inside the transition transaction from the same events that drive metrics.
- `TC Escalation Policy` / `TC Escalation Event` with dedupe key `(ticket, policy version, threshold, segment)`; delivery through the existing outbox.
- Business-time calculation is a pure function of (calendar version, interval) and is unit-testable without the database. Thresholds and targets are configuration; no company-wide defaults are imposed.

## Update 2026-11-26 — SLA and escalations built
The schema above was implemented as designed, with these concrete choices:
- `TC Ticket SLA Instance` stores `target_minutes`, `consumed_minutes` and `running_since` (rather than `paused_seconds`): on pause the business minutes used so far are banked and `due_at` is cleared; on resume `due_at` = now + remaining budget in business time.
- Business-time arithmetic is in `tc_workflows/business_time.py` (pure functions, DST-safe, unit-tested including an inverse property).
- Policy selection: the most specific Published policy matching ticket type / priority / responsible organisation; no policy means no SLA.
- Escalation dedupe key also includes the recipient. Recipients are re-checked against ticket scope; a recipient without access gets nothing and the event is recorded as suppressed.
- A breached clock stays Breached even if the work is later resolved.
