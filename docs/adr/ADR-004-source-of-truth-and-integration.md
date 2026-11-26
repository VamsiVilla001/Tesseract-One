# ADR-004 — Source of truth and integration strategy

Status: Accepted (Phase 0 scope) · Spec: handoff §1, §4, §7

- `TC Ticket` is the single authoritative work/approval lifecycle. Domain results (leave, purchase, asset) will be linked transactions owned by their domain app; no second state machine.
- Phase 0 uses an **internal `TC Person` directory with a stable key**, `hrms_employee` reserved (read-only, disabled) for the Phase 2 migration to the HRMS Employee link. No HRMS/ERPNext/Helpdesk is installed now.
- Helpdesk, if ever enabled, maps 1:1 to a `TC Ticket` through an adapter with explicit field ownership and idempotent sync keys (`TC Integration Mapping`, not yet built). No reciprocal hooks.
- ERPNext Company/Customer/Project links are reserved fields only (`legal_company`, `erpnext_customer`).
- External effects (notifications, future integrations) go through the **durable outbox** (`TC Outbox Event`): written in the same transaction as the ticket event, deduplicated by `event_key`, delivered after commit by a worker with retry/backoff and a Dead state. Recipients are re-checked against the scope predicate at delivery.
- Placeholders (HR grievance, leave, expense, purchase ticket types) exist but are **inactive** and labelled "(placeholder - disabled)".
