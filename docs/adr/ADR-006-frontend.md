# ADR-006 — Frontend: Vue 3 + TypeScript SPA without frappe-ui

Status: Accepted (deviation from handoff §4 recommendation). Design-system section superseded by ADR-009.

The handoff recommends Frappe UI. For Phase 0/1 a dependency-light Vue 3.5 + TypeScript + Vite SPA is used instead (Vue is the only runtime dependency), served by Frappe at `/tc` (`www/tc.py`, built assets under `public/frontend`). Reasons: smaller attack/maintenance surface while the permission model settles, no Tailwind pipeline, accessible semantic HTML by default. All data flows through whitelisted endpoints (`api/*`), CSRF-protected, errors surfaced with retry, no optimistic fake success. Frappe UI components can be adopted later without API changes.

Implemented screens: My Work, Ticket List, Create (dynamic type fields), Ticket Detail (actions, assign picker, comments, relationships, metrics, audit timeline), Department Queue, Approval Inbox, Board (drag = *request* transition), Configuration (read-only view). Organisation switcher, breadcrumb, loading/empty/error states, status as text. Pending: calendar/timeline, archive, saved views, attachments UI, notifications bell, mobile polish, component tests beyond the API client.

## Update 2026-11-26 — Tesseract Design System
The UI now follows the Tesseract Design System (Figma `Tesseract-Design-System`): dark semantic colour tokens, Transducer/Manrope type ramp, spacing scale, violet/live glow effects, and the Header, Breadcrumb, Chip and Stat/Result-cell components, all as CSS custom properties in `frontend/src/style.css`. The layout moved from a sidebar to the system's top header.
- The system is a marketing/case-study kit: it has **no form, table, button or board components and no light theme**. Those are derived from its tokens (pill controls from Chip, square surfaces, overline table headers) and should be reviewed by design.
- **Manrope** is bundled (`@fontsource/manrope`). **Transducer** is a licensed font: it is loaded from the viewer's installed fonts via `local()` and not redistributed; without it headings fall back to Manrope. A web-font licence/hosting decision is needed before rollout.
- Status is still always text; chip dots only reinforce it. Contrast of `--fg-3` on `--bg` is ~7:1; `--fg-4` (~3.9:1) is used only for placeholders/empty states.

## Update 2026-11-26 (2) — Light and dark themes
Both themes ship. Dark uses the Figma semantic tokens as-is. **The Figma file defines no light tokens**, so the light theme is derived from the same palette (inverted neutrals, accent kept, text accents darkened for contrast) under `:root[data-theme='light']` and needs design sign-off. The choice is saved per browser (`localStorage`), otherwise follows the operating system preference, otherwise dark. The header toggle is a text button ("Light mode"/"Dark mode") with `aria-pressed`; the Figma theme-toggle icon is not used yet because it is drawn for the dark header only.
