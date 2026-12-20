DecisionBar is the case header and the approval in one band: urgency, title, four key facts and the person's action. It sits at the top of a case and answers "what is this and what do I do".

Props: `caseId`, `urgency`, `overdue`, `state`, `title`, `subtitle`, `facts` (four `{label, value, note}`), `mine`, `actHint`, `lockedHint`, `onApprove`, `onReject`, `onAsk`.

- When `mine` is false the action row becomes a lock line that says who the case waits on. Never hide the band.
- Facts, in order: units needed, units proposed, approver, due.
- The approve button opens `ConfirmDialog`; it never approves directly.
