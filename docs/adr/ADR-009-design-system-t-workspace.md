# ADR-009 — Design system: "T - Design Workspace" replaces the BGIS-derived system

Status: Accepted. Supersedes the design-system part of ADR-006.

Source: Figma file `y8EpmeN4pmtmvqeZnt2QgL`, page "Web / Components" (node 109:336) plus the landing-page designs (node 168:928).

What changed in `frontend/src/style.css`
- Palette: Immortal #7800FF (primary), Mystic #1E0139, Gravity #00FFAE (secondary), Haven #001E14, Midnight 900 #0C0C0C / 800 #333, Wild sand #F3F3F3, error #D41313.
- Type: Transducer Extended Bold, uppercase, for headings (Title M 28/32 page titles, Title XS 16/20 section titles) and navigation (14/16; selected = Extended Black in the accent). Manrope for all text (xs 12, sm/base 14, lg 16, xl 20).
- Components: 60px header with the logomark; buttons are square, Manrope Medium 14, primary purple / secondary green with a hatched dark hover; underline-style fields and dropdowns; cards are page-coloured with a 1px border; breadcrumbs in Manrope uppercase with an ExtraBold current item. No glows. The only round control is the icon button.
- Light and dark are both defined by the file (light = Wild sand background, Midnight text, Immortal as the selected colour), so the light theme is no longer derived.
- Logo: the file's logomark and wordmark are used in the header and the sign-in page (`frontend/src/assets/brand-t/`).

Not defined by the file, therefore derived and needing design sign-off: muted text greys, table hairlines, chips/status tags, textarea box, the green used for "done" on the light theme, tables, the board, and stat numerals.

Transducer remains a licensed font loaded from the viewer's installed fonts (`local()`); it is not bundled. Manrope falls back when it is missing.
