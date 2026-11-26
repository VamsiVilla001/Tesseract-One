# Ticketing API v1

Base: `/api/method/tesseract_central.api.<module>.<fn>`. Reads GET/POST; mutations POST only (CSRF header `X-Frappe-CSRF-Token`). Actor is always the session user.

## Errors
HTTP status + JSON `{"exc_type": "...", "tc_error": {"code": ..., ...}, "_server_messages": ...}`

| code / exc_type | HTTP | meaning |
|---|---|---|
| validation / TCValidationError | 417 | bad input (`field` detail) |
| forbidden / TCForbidden | 403 | action not permitted |
| not_found / TCNotFound | 404 | missing **or** not visible (indistinguishable) |
| invalid_transition / TCInvalidTransition | 409 | not allowed from current state / guard failed |
| conflict / TCConflict | 409 | stale `expected_version` (`current_version` detail) or reused `request_key` with different payload |
| rate_limit / TCRateLimited | 429 | per-user limit |

## `tickets.*`
Reads: `meta`, `list_tickets(filters, scope, search, order_by, page, limit, organisation)`, `get(ticket)`, `my_work`, `department_queue`, `approvals_inbox`, `board`, `suggest`, `export_csv`, `candidates(ticket)`.
Mutations: `create(data, request_key)`, `assign(ticket, owner, expected_version, reason, assignees, allow_cross_org, request_key)`, `transition(ticket, action, expected_version, reason, evidence, request_key)`, `add_comment(ticket, body, visibility, request_key)`, `add_relationship`, `waive_relationship`, `revise_deadline`, `route_to_queue`, `set_client_visibility`, `add_participant`, `remove_participant` — all state-changing ones require `expected_version`.
`get` returns `actions` (what the caller may attempt), `viewer`, `events`, `metrics`, `relationships` (visible only), `comments`.

## `organisation.*`: `my_context`, `switch_organisation`, `directory`, `org_tree`. `imports.*` (admin): `stage`, `preview`, `confirm`, `reject_row`. `portal.*` (clients): `list_tickets`, `get`.

## Slice 3 additions
- `tickets.upload_attachment(ticket, visibility, supersedes)` — multipart POST, field `file`; `tickets.download_attachment(attachment)` — always served as a download, never inline.
- `tickets.get` now returns `attachments` (all versions) and `sla` (clocks per lifecycle segment).
- `portal.meta`, `portal.create(data, request_key)`, `portal.add_comment(ticket, body, request_key)`, `portal.decide(ticket, action, expected_version, reason)` (only `approve` / `request_rework`, only with a pending approval), `portal.download_attachment(attachment)` (External files on published tickets only).
- Client payloads can set only `project`, `ticket_type`, `subject`, `description`, `custom_fields`; routing, priority and visibility come from configuration.
