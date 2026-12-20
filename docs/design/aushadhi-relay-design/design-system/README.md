Aushadhi Relay is a decision console for district medicine supply: it watches stock, explains a shortage, proposes a transfer and waits for a named person to approve. Design every screen so a tired officer can answer one question in under ten seconds: what needs me, and is it safe to approve.

## Content fundamentals

- Write plain, short, verb-first copy for a district health officer, often on a phone, often in Hindi. One idea per sentence. Say "Review and approve", "Ask a question", "Reject". Never "Submit" or "Proceed".
- Say who did what, by name or role: "AI proposed", "Code verified", "Anita Singh must approve". Never passive ("it was decided").
- Numbers carry units and a word: "1.8 days of cover left", "420 units". Dates are relative first ("due in 3 h"), absolute on hover or in the audit trail.
- Every AI statement cites a record: `R1`, `R2`. If it cannot cite, it does not appear.
- Ship English and Hindi together. The toggle is `EN` / `हिं` in the top bar. Hindi runs at 15px on a 26px line (`body` plus 1px), never shorter.
- No emoji, no exclamation marks, no celebratory copy. Success is a quiet check and a word.
- Footer text is fixed: "Synthetic data. Decision support only. A person with authority approves every transfer." Keep it on every screen of the demo.

## The three actors

Colour and shape tell the reader who is speaking. Each actor has one treatment everywhere.

| Actor | Meaning | Treatment |
| --- | --- | --- |
| AI proposes | A suggestion, never final | `ai` text on `ai-tint`, always a **dashed** outline, spark icon |
| Code verifies | Deterministic checks passed | `brand` fill, check icon, solid |
| A person approves | The decision | `human` fill, the heaviest object on the screen, user or check icon |

Use `ProvenanceRail` wherever a decision is shown. Never give the AI a solid fill or the approve button an AI colour. On dark ground use `ai-bright`, `brand-bright` and `human-bright`.

## Visual foundations

- **Ground.** Warm paper: `surface-page` behind `surface` panels with a 1px `line` and `shadow-1` (a lit top edge and a long soft drop). The left rail and sign-in panel are the one dark ground, `rail`, in both themes, with `rail-ink` and `rail-muted` text.
- **Brass is the only ornament.** `accent` and `accent-bright` colour the product mark and nav count pills. Never use brass for status, buttons or text links. Wells and table heads use `surface-sunken`. Text is `ink`, secondary text `ink-muted`; nothing lighter carries meaning.
- **Urgency is shape plus word plus colour.** critical = filled diamond, high = triangle, medium = disc, low = ring. The word is always printed. Critical and high are distinct by shape, not only by `danger` against `high`.
- **Days of cover is the hero number.** Set it in `numeral-xl` on a `CoverGauge`. Thresholds sit at 3 and 7 days. A row shows the compact gauge, a case shows the large one.
- **Type.** Instrument Sans for UI (`title`, `body`, `body-sm`, `label`), Newsreader for page and case titles and the numbers that matter (`display-lg`, `display-md`, `numeral-xl`), IBM Plex Mono for ids and batch numbers (`mono-sm`). Devanagari falls back to Noto Sans Devanagari.
- **Spacing.** Panel padding `space-5`; gap between sections `space-6`, inside a panel `space-4`. Targets are 44px high, 34px only for `sm` buttons inside dense rows. Give numbers room: never set a `numeral-xl` closer than `space-4` to another element.
- **Radii.** `radius-md` (12px) for controls and rows, `radius-lg` (20px) for panels, the decision bar and tiles, 24px for dialogs, `radius-pill` for count pills and the language toggle.
- **Focus.** 2px solid `focus` with 2px offset on every interactive element. It holds 3:1 on `surface` and `surface-page` in both themes.
- **Dark theme.** Same file, `data-theme="dark"`. Fills that lighten in dark take `on-brand` and `on-human` text, never white.
- **Motion.** One motion only: the live-shortage pulse on the map. It stops under `prefers-reduced-motion`. Nothing else animates.
- **No** gradients, no coloured left-border cards, no decorative icons, no stat tiles without a label and a unit.

## Layout

- Desktop: 240px dark left rail, 64px translucent top bar, content to 1280px with 32px page padding and 32px between sections. Case detail is a two-column split: 360px right column that sticks below the top bar.
- Under 860px the rail becomes a bottom tab bar and columns stack. The decision bar stays first.
- Page order on a case: **Decision bar** (title, 4 facts, your action) then **Briefing**, **Stock cover**, **Transfer plan**; the right column holds **Who decided what**, **Safety checks**, **Audit trail**.
- The approve button never sits alone. It opens `ConfirmDialog`, which restates medicine, destination, quantity and the approver's authority, and needs a checked acknowledgement before it enables.
- Inbox is a triage table sorted by urgency, then deadline. One row, one case, one "Your turn" marker.

## Iconography

Line icons, 24px grid, 1.9px stroke, round caps, `currentColor`, served by `Relay.Icon` (inbox, list, plus, chat, home, map, chart, shield, check, x, spark, clock, user, arrow, search, alert, lock, truck, chevron, code). The product mark is a plus on a `brand` square. The Google "G" is the only multicolour glyph and appears only on the sign-in button. Never use emoji.

## Accessibility rules

Text holds 4.5:1 on the ground its token names, in both themes. Status is never colour alone: pair with a glyph and the word. Every control is keyboard reachable with a visible focus ring. The map is decorative support; every fact on it also appears as text in the plan.

## Using the components

Load `tokens.css`, `components/bundle.css`, React 18, then `components/bundle.js`, and read components from `window.Relay`. Wrap the app root in an element with class `rl`. Screens in the Screens group show the full composition: sign in, inbox, case, overview.
