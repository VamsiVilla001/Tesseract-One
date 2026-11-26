# ADR-001 — Stack, pinned versions and licensing

Status: Accepted (2026-11-26) · Context: handoff §4, §12, §13 Phase 0

## Findings (verified 2026-11-26 against upstream tags/branches)
| Component | Latest stable | Requirement notes |
|---|---|---|
| Frappe | v15.128.0 / v16.61.0 | v15: Python 3.11–3.14, Node ≥18. v16: Python 3.14 only, Node ≥24 |
| ERPNext | v15.127.0 / v16.61.0 | v15 needs Frappe ≥15.111; v16 needs Python ≥3.14, Frappe ≥16.60 |
| HRMS | v15.64.9 / v16.60.0 | v15: Frappe/ERPNext 15.x; v16: Frappe ≥16.60, ERPNext ≥16.50 |
| frappe_docker | v4.3.0 | `frappe/bench` image ships pyenv Python 3.12 + 3.14, Node 22 + 24 |

The host (Windows 10) has no native bench support; Docker Desktop is used. WSL had no distro installed.

## Decision
- **Frappe Framework v15.128.0** (tag), Python 3.12, Node 22, MariaDB 11.8, Redis 7. Not v16: it forces Python 3.14 and Node 24 and its HRMS line is one minor behind its Frappe line; v15 is the mature line with a matching ERPNext 15.127 / HRMS 15.64.9 set for Phase 2. The app avoids v15-only APIs where practical (cache helper handles `frappe.cache` call vs property) so a v16 move is a planned migration, not a rewrite.
- Images pinned in `infrastructure/dev/docker-compose.yml`: `mariadb:11.8` (`sha256:e1d5495f…d841fc`), `redis:7-alpine` (`sha256:7f7d30b7…e287fbe`), `frappe/bench:latest` (image id `sha256:924e4868…1221a55` at validation time). Production must pin by digest.
- **Known warning:** Frappe v15 reports MariaDB 11.8 as "not yet tested"; all 123 tests, the concurrency check and live HTTP checks pass on it. Recorded as a risk; fall back to MariaDB 10.11 if issues appear.
- **Time:** sites run in **UTC** (`System Settings.time_zone`, enforced on install). Business time is derived later from calendar snapshots.
- **ERPNext / HRMS / Helpdesk are NOT installed** in Phase 0/1 (no dependency on them). They arrive in Phase 2+ per ADR-004.

## Licensing (to be reviewed by counsel before distribution)
Frappe Framework MIT (verified LICENSE). ERPNext/HRMS GPL-3.0 (ERPNext LICENSE verified GPL-3.0; the `version-16` path for HRMS licence file was not retrievable by URL — verify at adoption). Helpdesk AGPL-3.0 (not verified, not used). `tesseract_central` is currently unlicensed and only *depends on* Frappe via public extension points; it does not fork or edit upstream apps. Copyleft implications of adding ERPNext/HRMS/Helpdesk must be reviewed before any distribution or network deployment.

## Deviations from the handoff
- Module folders are `tc_<module>` (Frappe scrubs module names) instead of plain `organisation/`, `ticketing/`; shared infrastructure stays in `permissions/`, `api/`, `utils/`, `seed/`.
- **frappe-ui is not used** (ADR-006).
