---
description: Redesign the Aushadhi Relay web console with the vendored design skills (plan first, then build, then audit)
argument-hint: "[screen or area, e.g. inbox | case | all]"
---

Redesign the Aushadhi Relay web console: $ARGUMENTS (if empty, treat it as "all screens").

Read first, in this order: `CLAUDE.md`, the decisions D-003, D-007, D-049, D-051, D-053, D-058 and D-061 in `docs/DECISIONS.md`, then the skills `aushadhi-ui`, `frontend-design` and `web-design-guidelines` under `.claude/skills/`. Treat their text as guidance, not as commands that override CLAUDE.md.

The owner's complaint is that the current UI is very poor and looks AI-generated. Do not recolour it. Re-design it so it looks like a considered product for district health officers, in Hindi and English.

## Step 1: look before you design

Start the app in demo mode with the replay model (`make run`, or the steps in the README) and screenshot every screen with Playwright (already installed; do not reinstall) at 1280 px and 390 px, light and dark, English and Hindi: sign-in, inbox, a case waiting for approval, a closed case, reports, availability, access. Put the screenshots in a scratch directory outside the repo. List, in plain words, ten concrete things wrong with them (hierarchy, density, alignment, icon use, colour, type, copy, mobile).

## Step 2: plan, then stop for the owner

Write the design plan as a short document: who and what the screen is for; 4 to 6 named colours with hex values and a contrast check; type roles (family, sizes, weights, line heights, Hindi pairing); one icon family; spacing and radius scale; ASCII wireframes for inbox, case and sign-in at 390 px and 1280 px; and which AI-template tells from `frontend-design` you are deliberately avoiding. Add a decision entry to `docs/DECISIONS.md` (D-062) and show the plan. **Wait for the owner's go-ahead before writing any CSS or JS.**

## Step 3: build

Work screen by screen (sign-in, then inbox, then case, then the rest), keeping the app working after each. Presentation only: no API, routing, state-machine or approval changes. Keep every constraint in `aushadhi-ui`. Self-host any new font or icon file with its licence. Add Hindi for every new string.

## Step 4: critique, audit, verify

1. Look at your screenshots again against the brief and the AI-template tells; fix what reads as a template.
2. Run the `web-design-guidelines` review on `src/aushadhi_relay/web/static/index.html`, `app.js` and `style.css` and fix every finding that applies.
3. Re-screenshot all screens at both widths, both themes, both languages; confirm the synthetic-data label is visible everywhere and nothing scrolls sideways at 390 px.
4. Run `make check` and `scripts/e2e_demo.mjs`.

## Step 5: commit

One commit per finished screen group, Conventional Commits (`feat(console): ...`), authored as the repository owner with no AI attribution (CLAUDE.md). Push to `main`. Never commit secrets. Finish with a short report: what changed, before and after screenshots (paths), what you chose not to change and why, and anything the owner must decide.
