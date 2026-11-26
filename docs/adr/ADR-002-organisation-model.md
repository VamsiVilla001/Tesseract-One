# ADR-002 — Organisation, identity and reporting model

Status: Accepted · Spec: handoff §2, §3, §9

Independent structures, each its own DocType family (no structure is inferred from another):
1. **Group / business unit** — `TC Organisation` (type Group / Business Unit / Shared Service, parent tree, `legal_status` defaults *Unconfirmed*). One group root + configurable operating units; Tesseract, SKWAD and IXG are *data* (synthetic seed), never code.
2. **Geography** — `TC Region` (IANA timezone validated).
3. **Functional organisation** — `TC Organisation Unit` (recursive department/team/sub-team, exact source labels, status *Draft* until management confirms) and `TC Unit Scope` (a unit *within* an organisation/region; shared departments have one scope per organisation, each with its own heads/members).
4. **Identity** — `TC Person` (one verified identity ↔ at most one Frappe user; status Pending Verification / Active / Inactive / Quarantined). Names never merge identities.
5. **Memberships** — `TC Organisation Membership` and `TC Unit Membership`: effective-dated, states Proposed/Active/Suspended/Ended; activation requires evidence and stamps the confirmer; overlapping and second-primary rows rejected. No primary employer is inferred (Excel primary company is blank for all 120 rows).
6. **Reporting** — `TC Reporting Relationship` (Primary/Functional/Dotted Line): self and loop prevention, one primary manager per scope+period. Dotted lines grant no work visibility.
7. **Authority** — `TC Leadership Appointment` (HOD/lead as a *scoped appointment*), `TC Delegated Authority`, `TC Role Grant` (role × org/unit/project/client/case × dates; only TC capability roles grantable).
8. **External** — `TC External Organisation`, `TC Client Membership` (separate from employee membership; project scope; all-projects only for client admins), `TC Project` / `TC Project Membership` (minimal references).

Import (`TC Import Batch/Row`): checksum + raw values + source row retained; dry-run preview; confirm creates *unverified* people and *proposed* memberships only; idempotent by batch key and Slack-handle match; never revokes/deletes on omission; unresolved rows stay quarantined.

Consequences: access is computed from effective-dated relationships at request time, so transfers and offboarding take effect immediately (cache invalidated on every change). Full HR lifecycle, HRMS Employee link and onboarding/offboarding flows are Phase 2.
