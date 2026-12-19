---
name: aushadhi-ui
description: Product brief, hard constraints and verification steps for redesigning the Aushadhi Relay web console (src/aushadhi_relay/web/static). Use with frontend-design and web-design-guidelines whenever the console's look, layout, icons, fonts or colours change.
---

# Aushadhi Relay console: product brief and constraints

Use together with `frontend-design` (direction) and `web-design-guidelines` (audit). This file holds only what is specific to this product.

## Who it is for

- **Store and pharmacy officers** at district facilities: check a case, confirm a count, reply to a request. Often on a mid-range phone, on a weak connection, in Hindi or English.
- **District and block health officers** (CMO, DPM, store in-charge): review a proposed transfer and approve or reject it. Decision-makers who read for 30 seconds between other work.
- **The owner and reviewers** looking at a public demo: need to understand in one screen what the system does and that a person signs off.

The primary job of every screen is one question: **what needs a person's decision now, and what is the evidence?** Design from that, not from a dashboard template.

## What the product is (so the design can say it)

Detect a shortage, investigate it, propose a transfer, verify it in code, and a human signs off. Evidence, the verification result and the sign-off are the product; make them the visual centre of a case. The AI's part must be visible and bounded (what it proposed, what code checked, who approved), never dressed up as a person or a chat bot.

## Hard constraints (do not break)

1. **Human approves, agents never do** (D-003). No UI path, label or shortcut may suggest an agent approved, dispatched or closed anything. Approve and reject controls appear only for the roles that may use them. Do not change approval behaviour or API calls.
2. **Synthetic-data label stays visible at every width and on the sign-in screen** (D-007, D-053). Restyle it, never remove it.
3. **Framework-free, no build step** (D-049): vanilla JS in `app.js`, CSS in `style.css`, HTML in `index.html`. No npm runtime dependency, no CDN, no inline scripts. The CSP is strict (`font-src 'self'`, no third-party requests), so fonts, icons and images are files in `static/` served from the same origin.
4. **Icons**: one icon family, inline SVG (a `<symbol>` sprite or small helper), self-hosted. Use a permissively licensed set (Lucide is ISC, Phosphor is MIT) and put its licence text in the repo. No emoji as icons. Icon-only buttons need an accessible name.
5. **Fonts**: self-hosted variable fonts under `static/fonts/` with their OFL licence file next to them. Hindi (Devanagari) is first-class: any Latin typeface must be paired with a Devanagari face of matching weight and x-height, and every screen must be checked in Hindi. Changing typeface is allowed; adding a font without its licence is not.
6. **Status is never colour alone** (icon or text as well). Meet WCAG 2.2 AA contrast in light and dark. Visible focus, full keyboard use, `prefers-reduced-motion` respected, no motion that is not feedback for an action.
7. **Responsive**: works at 390 px wide as the primary phone case and at 1280 px; no horizontal scroll; tap targets at least 44 px on phones.
8. **Hindi and English**: all user-visible strings go through the existing `t()` translation table in `app.js`. Add a Hindi string for every new English string. Allow roughly 30% more length in Hindi; no fixed-width labels.
9. **No secrets, no real data, no personal data** in screenshots, fixtures or commits. Demo data is synthetic (district "sampleganj").
10. **Do not change behaviour**: routes (`#/inbox`, `#/case/<id>`), API calls, state handling, event handling and audit paths stay as they are unless a decision is recorded first. A redesign changes markup, CSS and presentation helpers.

## Current look, and what to move away from

The current console (D-053, D-058) uses a dark navigation rail, a gradient logo tile, 18 px rounded cards with soft shadows, and teal, indigo and violet accents. That is the default SaaS dashboard look. It does not say anything about medicine supply, districts or decisions. Do not just recolour it: re-decide layout, hierarchy, type scale, density and iconography from the subject (stock, batches, routes, facilities, signatures, registers, forms). Keep the information, change how it is organised and shown.

Things that usually need attention here: the inbox (should read as a triage list with urgency and age, not a grid of cards), the case page (evidence, proposal, verification and sign-off as one clear sequence), numbers and tables (aligned, grouped the way the district reads them, e.g. 1,32,600), the district map, empty and error states, and the sign-in screen.

## Process

Follow `/redesign-ui`. In short: screenshot the current screens first; write the design plan (palette with named hex values, type roles, layout wireframes for inbox, case, reports, sign-in, 390 px and 1280 px); record the decision in `docs/DECISIONS.md` before building; build; self-critique against the AI-template tells in `frontend-design`; audit with `web-design-guidelines`; fix; re-screenshot.

## Verification (all required before commit)

- `make check` passes (ruff, mypy --strict, pytest). `tests/test_console_assets.py` and `tests/test_e2e_console.py` guard the console; update them only when the markup they assert on changes on purpose.
- Screenshots with Playwright at 390 px and 1280 px, light and dark, English and Hindi, for: sign-in, inbox, a case with a proposal waiting for approval, a closed case, reports, availability, access. Check the synthetic-data label is in each.
- `scripts/e2e_demo.mjs` still runs against a local server (`make run`, demo mode with `LLM_MODE=replay`).
- Commit as the repository owner only (see CLAUDE.md): Conventional Commits, no AI attribution lines. Push to `main` after the milestone commit. Never commit secrets.
