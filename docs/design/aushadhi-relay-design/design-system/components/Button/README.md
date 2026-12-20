Button is the single action control, in five variants. Use `primary` for the one safe action on a screen, `approve` only for the human decision, `secondary` for everything else, `ghost` for low-emphasis actions and `danger` for rejection.

Props: `variant` (`primary`, `approve`, `secondary`, `ghost`, `danger`), `size` (`sm`), `icon` (an `Icon` name), `disabled`, `onClick`.

- One `approve` per screen. It is the heaviest control and belongs to a person.
- Label with a verb and the object: "Review and approve", not "Submit".
- A disabled approve button must be explained by the control next to it, for example an unchecked acknowledgement.
