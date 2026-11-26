# ADR-005 — Ticket engine: data-driven workflow, versioning, concurrency, idempotency

Status: Accepted · Spec: handoff §6

- **Workflows are data.** `TC Workflow` (code + version, Draft→Published→Retired) holds states (canonical groups for reporting) and transitions (actors, guards, effects). Published versions are immutable; tickets pin `workflow` and `type_version`. The baseline lifecycle ships as editable seed data (`seed/baseline/*.json`), not code. Guards/effects are enumerated values; no user-supplied code is ever evaluated.
- **Ticket types** are versioned schemas (`TC Ticket Type Version`): typed fields (text/number/date/choice/reference/attachment) validated server-side; published versions immutable. Visibility may be narrowed from the type default, never widened.
- **Service layer only** (`tc_ticketing/service.py`). Each mutation: session actor → visibility (404 if hidden) → row lock (`FOR UPDATE`) → mandatory `expected_version` → workflow actor/guard checks → state + version + append-only event + outbox row in one transaction. Reads inside the lock use `FOR UPDATE` because REPEATABLE READ snapshots can be stale. Comments don't advance the state version.
- **Idempotency** (`TC Idempotency Record`): inserted before work so a concurrent duplicate blocks on the unique index then replays; same key with different payload → conflict. Verified with 4 parallel connections.
- **Invariants:** one active accountable owner (unique `owner_slot`), unique `(ticket, sequence)`, separation of duties on review, no eligible reviewer ⇒ cannot submit, mandatory children/blockers gate resolution/closure unless an authorised waiver is recorded, loops rejected, reopen starts a new lifecycle segment, terminal tickets read-only.
- **Metrics** derived from events per lifecycle segment; unmeasured = null. Business-time/SLA is Slice 3.
- Approval mode implemented: parallel all-required. Sequential/quorum: pending.
