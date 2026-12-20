Briefing is the AI's explanation of the shortage, set apart by a dashed outline and tinted ground, with a headline, a short paragraph and tappable record citations. Use it directly under the DecisionBar.

Props: `headline`, `parts` (strings and `{ref}` citation markers in reading order), `sources` (`{ref, label}`).

- Each factual sentence ends in a citation. Selecting a citation filters the source list to that record.
- Keep the body under 60 words. If the AI was unavailable, show the rules' own summary and say so in the badge.
- Swap `headline` for the Hindi string when the language toggle is `हिं`.
