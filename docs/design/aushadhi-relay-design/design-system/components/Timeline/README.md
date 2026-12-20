Timeline is the append-only audit trail. Each line carries a time, an actor dot (AI, code, person), a title and an optional detail.

Props: `events` (`{time, actor: 'ai' | 'code' | 'human', title, detail}`).

- Never edit or reorder past events. New events append at the bottom.
- Titles say what happened in past tense; details carry the number or citation.
