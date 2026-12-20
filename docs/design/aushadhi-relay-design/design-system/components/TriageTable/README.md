TriageTable is the inbox queue: one row per case, sorted by urgency then deadline, with the compact cover gauge and who the case is waiting on. Use it for Inbox and All cases.

Props: `rows` (array of `{id, urgency, overdue, medicine, facility, state, days, target, need, waiting, sla, mine}`), `selected`, `onSelect(id)`, `label`.

- The last column shows "Your turn" when `mine` is true, a chevron otherwise.
- Rows are buttons. The whole row is the target.
- Under 860px the cover, need and waiting columns hide; keep urgency, title and the action marker.
