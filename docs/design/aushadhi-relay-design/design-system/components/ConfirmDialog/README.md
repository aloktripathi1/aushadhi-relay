ConfirmDialog is the last step before stock moves. It restates the decision in a table and keeps the confirm button disabled until the approver checks an acknowledgement.

Props: `title`, `lead`, `lines` (array of `[label, value]`), `ack`, `confirmLabel`, `onConfirm`, `onCancel`.

- Always include medicine, destination, quantity and the approver's authority in `lines`.
- The cancel action is "Go back", not "Cancel".
- Trap focus inside the dialog and return it to the approve button on close.
