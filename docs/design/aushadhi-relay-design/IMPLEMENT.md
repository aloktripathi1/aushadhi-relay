# Implement the Aushadhi Relay redesign in the live app

Goal: restyle the existing console at `/ui/` (vanilla JS, no framework, no build step) so it matches this design exactly. Keep every behaviour, API call, route, role rule and the EN/Hindi toggle. This is a visual and structural redesign, not a rewrite.

## Source of truth, in order

1. `screenshots/*.png`: the target at 1280px, light and dark. Fonts in them are system fallbacks because the capture sandbox had no web fonts; the real fonts are named below.
2. `design-system/components/*/preview.html`: live markup and states for each piece. Open them in a browser.
3. `design-system/components/bundle.css`: the finished stylesheet. Port it, do not reinvent it.
4. `design-system/tokens.css` and `tokens.json`: every colour, radius, space and type value. Use the variable names as they are.
5. `design-system/README.md`: usage rules. Follow them.
6. `design-system/components/bundle.js`: the markup each component produces (React here). Reproduce the same DOM and class names in the app's own `h()` helper. Do not add React.

If two sources disagree, the screenshot wins, then bundle.css.

## Hard constraints

- No build step, no framework, no new runtime dependencies. Keep `style.css` and `app.js` as the two files, plus `fonts.css` and font files.
- Self-host fonts. Download Newsreader (opsz 6..72, weights 400 to 600), Instrument Sans (400 to 700), IBM Plex Mono (400, 500) and Noto Sans Devanagari (400, 600) as woff2 into `/ui/fonts/`, declare them in `fonts.css`, and delete the `@import` of Google Fonts from the copied CSS. Keep the existing preload pattern for the main font. Remove the old Inter and JetBrains Mono files if nothing else uses them.
- Dark mode: the app follows `prefers-color-scheme`. `tokens.css` uses `[data-theme="dark"]`. Keep both: put the dark values in `@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) { ... } }` and also keep the `[data-theme]` selectors so the design can be previewed by attribute.
- Root class: the design scopes everything under `.rl`. In the app, apply the same rules to `body` or `#shell` instead and drop the `.rl` prefix, or keep `.rl` on `#shell`. Pick one and be consistent.
- Keep accessibility: skip link, `aria-live` on `#app`, `aria-current` on nav, focus ring (`--focus`, 2px, 2px offset), `prefers-reduced-motion` handling, status never by colour alone.
- Keep Hindi working. Body runs 15px on a 26px line when `lang="hi"`.
- Do not change API paths, payloads, state handling or the 20 second refresh.
- Git: commit as `aloktripathi1` only. No Claude author or co-author trailers.

## Mapping: design piece to existing app function

Verify class names against the current `style.css` before replacing.

| Design piece | Where it lives now | What to do |
| --- | --- | --- |
| Tokens | `:root` block in `style.css` | Replace with `tokens.css` variables. Rename old vars (`--bg`, `--card`, `--ink`, `--muted`, `--line`, `--brand`, `--ai`, `--human`, `--ok`, `--warn`, `--bad`, `--crit`) to the new names, or add a compatibility alias block for one release and remove it after |
| AppShell, rail, top bar, footer | `#shell`, `#side`, `renderTabs`, `renderWho`, `renderCrumb`, `renderAgentStatus` | Dark `rail`, 256px, brass mark, count pills in `accent-bright`, 64px translucent top bar |
| SignIn | `renderLogin`, `.auth`, `.auth-brand`, `.auth-panel`, `.persona` | Dark rail ground with grid texture, serif headline, three-step trust list with dashed, solid and filled circles |
| StatTile | `.kpi` in `renderOverview` | `numeral-xl` serif value, label, one line of context, alert and good tones |
| Needs you now band | new, top of `renderOverview` | Lists cases where `my_actions` is non-empty, human-tint panel, "Open and decide" button |
| CoverGauge | `coverGauge`, `.gauge` | Zones at 3 and 7 days, pin, word badge. Add the compact form to case rows |
| TriageTable | `renderCaseList`, `renderAllCases`, `caseRow`, `.case-item`, board `BOARD` | One table, columns: urgency, medicine and place, cover, need, waiting on, action marker. Sort by urgency then deadline. Keep the board view in All cases if it exists, restyled |
| DecisionBar | `headerCard`, `actionsCard`, `pipeline` | One band: badges, serif title, four facts (units needed, units proposed, approver, due), action row. Approve opens the dialog |
| Briefing | inside `headerCard` (`.briefing`) | Dashed AI panel, serif headline, citation chips `R1..Rn` mapped from `evidenceChips` |
| TransferPlan, DistrictMap | `routeCard`, `planCard`, `optionCompare`, `districtMap` | Legs with big quantity, verified option radios, "AI chose this" badge. Keep real facility projection in the map, restyle only |
| ProvenanceRail | `agentCard`, `guideCard`, `safetyCard` | Three steps: AI proposed, Code verified, a person approves. Replaces the scattered trust copy |
| Timeline | `timeline`, `describe` | Time, actor dot, title, detail |
| ConfirmDialog | `confirmDecision` | Summary table plus required acknowledgement checkbox; confirm disabled until checked. Keep `danger` and `requireAck` options |
| Badges and chips | `chip`, `.badge`, `overdueChip` | Pills with a shape glyph and the word: diamond critical, triangle high, disc medium, ring low |
| Field Chat, Report a shortage, Reports, Access, Availability | `renderChat`, `renderReport`, `renderReports`, `renderAccess`, `renderAvailability` | Not designed here. Restyle with the same tokens, panels, buttons, inputs and table rules. Do not invent new patterns; reuse `.rl-panel`, `.rl-btn`, `.rl-input`, `.rl-seg`, `.rl-table` |

## Order of work

1. Fonts and tokens. App still works, looks slightly off.
2. Shell: rail, top bar, footer, language toggle, mobile bottom bar under 860px.
3. Sign-in.
4. Shared primitives: buttons, badges, panels, inputs, dialog.
5. Inbox and All cases (TriageTable).
6. Case page (DecisionBar, Briefing, Stock cover, Transfer plan, right column).
7. Overview.
8. Remaining tabs.
9. Dark mode and Hindi pass on every screen.
10. Remove dead CSS.

Commit after each step.

## Acceptance checks

- Serve the app with demo personas and capture sign-in, Inbox, a critical case, and Overview at 1280px in light and dark. Compare each with its screenshot; layout, spacing, type sizes, colours and radii must match. Differences are limited to real data.
- Repeat at 390px wide: rail becomes a bottom bar, columns stack, decision bar stays first.
- Keyboard only: tab through a case, open the approve dialog, confirm that approve stays disabled until the acknowledgement is checked, and that focus returns to the approve button on close.
- Switch to Hindi on the case page: no clipped text, line height holds.
- Contrast: text 4.5:1, focus ring and control borders 3:1 in both themes. The token pairs are already checked; do not introduce new colour pairs.
- Reduced motion on: the map pulse stops, nothing else moves.
- No console errors, no new network hosts.

## Do not

- Use gradients, coloured left borders, emoji, or brass for anything but the mark and count pills.
- Give the AI a solid fill or give the approve button an AI colour.
- Show an urgency colour without its glyph and word.
- Let any agent action approve, dispatch or close a case from the UI. Only the confirm dialog approves.
