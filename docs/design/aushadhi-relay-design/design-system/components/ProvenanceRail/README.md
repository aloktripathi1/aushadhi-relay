ProvenanceRail shows the three-step chain behind a decision: AI proposes, code verifies, a person approves. Use it on every case and on the sign-in and overview explanations.

Props: `steps`, an array of `{actor: 'ai' | 'code' | 'human', state: 'done' | 'now' | 'pending', title, detail}`.

- Order is fixed: AI, code, person. If the AI failed, replace the first step's detail with "Rules took over" and keep the step.
- The person step is `now` while waiting and `done` once approved; its title then names the approver.
- Do not add steps. Dispatch and receipt belong in the audit trail.
