# 13. Langfuse tracing (optional)

A second view of what the agents did, so you can read their reasoning and debug a failure. It is
**off by default**, it changes **nothing** about what the system does, and the audit log and the
cost ledger stay the only records (D-060).

## Turn it on

1. Install the optional package: `uv sync --extra langfuse` (the dev group already has it).
2. Create a project in Langfuse (Cloud or self-hosted, server 4.59.0 or later) and copy its keys.
3. Put them in `.env` (git-ignored; never commit them):

| Variable | Meaning |
|---|---|
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | Tracing is on only when **both** are set (and the package is installed) |
| `LANGFUSE_BASE_URL` | `https://cloud.langfuse.com` (EU, default), `https://us.cloud.langfuse.com`, or your own server |
| `LANGFUSE_TRACE_DEPTH` | `full` or `shallow`. Empty: `full` in development, `shallow` when `ENVIRONMENT=production` |

4. Run something with agents on, for example the recorded runs (free): 
   `make trace-demo` (one scenario) or `make eval-agents` (all of them).

The production image does not contain the SDK. To trace in production, build it on purpose, and
keep it `shallow` (or self-hosted) once real facility data is involved (D-057).

## What you see

One **trace per automatic run** of a case (`CaseService.advance`), named `case-run`, with the case
id as the Langfuse *session* (all runs of one case group together). Tags: `case:<id>`,
`scenario:<id>` (evals) or `source:api`, `mode:replay|record|live`.

```text
case-run                          <- scores: verifier_passed, fell_back_to_rules, ...
 |- investigator   (agent)        <- model, adopted or not, fell_back_to_rules, failure_kind
 |   |- investigator-llm  (generation)   prompt, answer, tokens, cost, replayed
 |   |- get_notes         (tool)         arguments, result
 |   '- investigator-llm  (generation)
 |- planner        (agent)        <- chosen rank, kept the rules' first choice
 |   '- planner-llm
 '- communicator   (agent)        <- agent or template briefing
     '- communicator-llm
```

**Scores** on every trace, computed from the events the run itself appended (read-only):

| Score | Meaning |
|---|---|
| `verifier_passed` | every plan submitted in this run had no verifier violations (absent if none was submitted) |
| `fell_back_to_rules` | an agent gave up and the deterministic rules carried on (comment lists which) |
| `blocked_by_guardrail` | code, not the model, stopped something: an unusable answer, an unknown tool, bad tool arguments, or a state-machine refusal (comment lists the codes) |
| `no_agent_decision` | no human-only action was taken by a non-human |
| `final_state` | where the run left the case |
| `llm_cost_usd` | what the provider billed in this run (0 for replays) |

## Shallow and full

| | `full` | `shallow` |
|---|---|---|
| Trace, agent spans, scores, tags | yes | yes |
| Token and cost totals (trace metadata) | yes | yes |
| One span per tool call and per model call | yes | **no** |
| Prompts, answers, tool arguments and results, summaries, rationales | yes (each capped at 30,000 characters) | **no** |
| Error text | yes | exception name only |

## Replays

Replayed runs are traced like live ones, flagged `replayed`, with **billed cost 0** (the same rule
as the ledger, so Langfuse totals are not inflated). The cost recorded when the cassette was made is
kept in the generation's metadata as `recorded_cost_usd`. Latency on a replay is the replay's, not
the original call's.

## What is deliberately not sent

User identity (no email, no `user_id`), session tokens, Google sign-in data, API keys (the OpenRouter
key is never in a request body), and budget or cap state. Nothing is read back from Langfuse.

## If Langfuse is down

Nothing changes. Export is asynchronous; every SDK call is guarded; after three failures the tracer
switches itself off for the process; the flush at exit and at server shutdown waits at most a few
seconds. Exceptions from the traced code pass through untouched. Tests prove this against a client
that always fails, one that hangs, and an unreachable server (`tests/test_tracing.py`).
