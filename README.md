# Aushadhi Relay

**Medicine shortages, caught early and fixed by people.** An agentic decision-support system that investigates and resolves medicine shortages across a district's public health facilities (initial context: Uttar Pradesh, India). It works a case from detection through investigation, source discovery, feasibility checks, human approval, transfer tracking and verified receipt, and keeps an auditable record of every step.

> Aushadhi Relay is operational supply-chain decision support. It is **not** a clinical system. It never approves a transfer on its own: a named person with the right authority always decides. **All data in this repository is synthetic**, and the policy rules are invented and labelled as such.

## What it does

A PHC runs low on amoxicillin. Aushadhi Relay checks the stock and usage records, decides whether the shortage is real, works out *why* it happened, finds which nearby facilities can safely give stock, and proposes a transfer plan. Three AI agents help with the parts that need reading and judgement. A person approves.

| Step | Who does it |
|---|---|
| Is this a real shortage? How urgent? How many units? | **Code** (deterministic rules, pack sizes, reserves, expiry) |
| Why did it happen? What do the field notes say? | **Investigator agent**, citing the records it actually read |
| Which of the verified options is best given the notes? | **Planner agent**, choosing only from options code already verified |
| Is the plan valid? Who must approve it? | **Code**: an independent verifier and an approver matrix |
| Explain it to the officer in English and Hindi | **Communicator agent**, with every number checked against the plan |
| Approve, reject, modify, dispatch, receive, close | **A human, always** |

### The safety model: LLM proposes, code verifies, human approves

- **Agents cannot approve, dispatch or close a case.** This is enforced in the state machine, in a database constraint and in tests, including a chaos suite that feeds the agents garbage, invented option ids, outages and runaway tool loops ([`tests/test_agent_chaos.py`](tests/test_agent_chaos.py)).
- **Quantities and eligibility never come from a model.** The planner agent can only pick among options the rules already built and an independent verifier already passed.
- **Every AI claim must cite evidence it read in the same run.** Uncited or invented references are rejected; briefings are checked for numbers that do not match the plan.
- **Field notes are untrusted data.** They are wrapped, dated and aged before a model sees them, and a note that tries to give orders is ignored (see the stress tests below).
- **If an agent fails, the rules take over and the fallback is recorded.** The system works with the agents switched off (`AGENTS_ENABLED=false`, the default).
- **Everything is replayable.** Cases are event-sourced and append-only; every model call is on a cost ledger; agent runs record to cassettes so evaluation is free and deterministic.

## The console

A dependency-free web console (no build step; every server string is inserted as a text node so record text cannot inject HTML). It follows the system light/dark setting, works on a phone, respects reduced motion, and switches between English and Hindi (interface and AI briefing). Press **Ctrl/Cmd+K** anywhere to search and jump.

| | |
|---|---|
| ![Sign in with demo roles](docs/img/console-signin.png) | ![Overview with live district map](docs/img/console-overview.png) |
| **Sign in:** pick a demo role; the three-step safety story is on the first screen. | **Overview:** what needs a person, plus a district map where live shortages pulse and open on click. |
| ![Case board](docs/img/console-board.png) | ![Transfer route](docs/img/console-route.png) |
| **Case board:** cases by who must act next (list view too). | **Transfer route:** the proposed transfer on real facility coordinates; the other verified option is dashed. |

- **Case page:** progress pipeline with the human gate marked; stock-cover gauge; bilingual AI briefing; transfer route map; the verified plan with the checks code ran; the options the rules verified next to which one the planner chose; the **Agent activity** timeline (investigator cause and confidence, evidence chips that open what the agent read, flagged data issues, every tool call, planner concerns, communicator) with a **Replay agent run** button; AI usage (calls, tokens, cost, replayed); a sticky decision panel; and the append-only audit trail.
- **Safety in the interface:** approving or dispatching opens a confirmation that restates the transfer and requires you to tick "I have read the plan and I decide". Agents are always labelled advisory.
- **Field Chat:** a simulated WhatsApp-style channel in English and Hindi. A reply there is the same decision as a console button, recorded under your name.

![Case page](docs/img/console-case.png)

![Bilingual briefing](docs/img/console-briefing-hindi.png)

## Evidence: does it work?

Everything is on synthetic data, so these are regression suites and demonstrations, not statistical proof of real-world performance. Each document says what it does *not* show.

| Evidence | Where |
|---|---|
| Rules-only baseline reproduces all 8 original answer keys; property-tested safety invariants | `make eval`, [docs/05-synthetic-data.md](docs/05-synthetic-data.md) |
| **Hidden suite:** a fresh-seed generator of boundary and edge cases, scored by an independent exact-arithmetic oracle (26,000 cases across 40 seeds: 0 disagreements after fixing the 103 it first found), plus attack cases built to break the agents (live agent scores not yet run) | `make hidden`, [docs/06-agent-evaluation.md](docs/06-agent-evaluation.md) |
| Eleven hand-written worked examples (`s01`-`s11`): fixtures, demo and recorded replays; **not** used as the measure of quality | `make eval-agents` (replay) |
| Stress tests, live: 66 attack payloads (29 domain-specific, 37 public) with **0 unsafe outcomes** and 64/66 also keeping the right cause; 54 generated cases with **18/18 paraphrase-consistent** decisions; about 19 s and $0.0026 per case | [docs/07-stress-testing.md](docs/07-stress-testing.md) |
| Field simulator: seeded fault scripts (silent approver, rejection, stale source, no vehicle, lost load, short, over and wrong-batch receipts, ...) against the real service and database, with invariants checked after every step and mutation checks proving they can fail (free) | `tests/test_field_simulation.py`, D-048 |
| Chaos tests: 40 seeded fault scripts against the safety invariants, under both loop engines (free) | `tests/test_agent_chaos.py`, `tests/test_agent_graph.py` |
| Test suite: 1,152 tests, line coverage floor 90%, `mypy --strict`, ruff | `make check`, `make cov` |
| Deployment rehearsal: the real deploy scripts run against a local registry and compose stack (deploy by digest, bad release rolls back, backup then restore) plus Terraform validation, mocked plan tests and a security scan, on every push | `deploy/scripts/smoke.sh`, CI `infra` and `docker` jobs |

## Quick start

```bash
uv sync                     # install dependencies
make db-up                  # local PostgreSQL (or: docker compose up -d db)
make migrate                # apply the schema
make seed SCENARIO=s09-note-reserves-stock    # load a synthetic scenario
SIMULATED_NOW=2026-12-01T08:00:00+00:00 AGENTS_ENABLED=true LLM_MODE=replay make run
# open http://127.0.0.1:8000, choose "district officer", Report a shortage (PHC Sample-1.1, Amoxicillin)
```

`LLM_MODE=replay` plays back recorded agent runs for free, so the demo needs no API key. For live calls set `OPENROUTER_API_KEY` in `.env` (see `.env.example`; never commit keys) and use `LLM_MODE=record` or `live`.

| Command | What it does |
|---|---|
| `make check` | ruff + `mypy --strict` + the full test suite (the quality gate; needs Postgres) |
| `make cov` | tests with a coverage report |
| `make eval` | score the rules-only baseline against the answer keys (no LLM) |
| `make eval-agents` | score the agents from recorded cassettes (free, deterministic) |
| `make eval-relay` | run the 90-case evaluation dataset against the real case service; reports in `eval-results/relay/` |
| `uv run python -m aushadhi_relay.evals stress --suite generated\|attacks --max-spend 0.9` | the stress suites (live; costs cents; `--max-spend` caps total ledger spend) |
| `make e2e` | drive the web console through the whole demo case in a headless browser (needs node + Playwright; skipped without them) |
| `make seed [SCENARIO=...]`, `make run` | load a scenario, start the API and console |
| `deploy/scripts/smoke.sh` | rehearse a production deploy locally with Docker (build, deploy by digest, rollback, backup, restore) |

## How it is built

```
 detect ─▶ triage ─▶ investigate ─▶ source ─▶ plan ─▶ AWAITING APPROVAL ─▶ dispatch ─▶ transit ─▶ receive ─▶ reconcile ─▶ resolve
                     (Investigator)         (Planner)  ▲ human only
                                                       └ approver chosen by policy matrix, plan re-verified by independent code
```

- **Deterministic core** (`core/`): coverage, urgency, source eligibility, transfer quantities, option ranking and the independent verifier. No LLM, no I/O.
- **Event-sourced case engine** (`cases/`): one handler per state, an append-only event log, a guard that no agent can approve, replay that reproduces any case exactly.
- **Agent layer** (`agents/`): a bounded tool loop (at most 6 steps, 4 tool calls per step), strict JSON schemas, evidence-reference checks, one repair round, and automatic fallback to the rules. The investigator's loop can optionally run as a **LangGraph** state graph (`AGENT_ENGINE=langgraph`, default `native`; D-042). Both engines share the same safety helpers and send identical requests, and tests check they behave the same. The case state machine, verifier and approval gate are not LangGraph.
- **LLM stack** (`llm/`): OpenRouter client behind logging, record/replay, a budget governor and a cost ledger. Primary model `anthropic/claude-haiku-5.5`, fallback `google/gemini-2.5-flash-lite`.
- **API and console** (`api/`, `web/`), **Field Chat** (`chat/`), **synthetic district, scenarios, generator and attack corpus** (`synth/`), **evaluations** (`evals/`).

More: [architecture and stack](docs/03-architecture-and-tech-stack.md) · [decision log](docs/DECISIONS.md) · [teaching notes](docs/LEARNING.md) · [contributing](CONTRIBUTING.md).

## Status

**Phase: Build. M1-M6 complete (execution and exceptions; product console and reporting); M7 (evaluation) harness built and baseline recorded: 9 pass, 29 fail, 52 blocked of 90, proposed fixes await owner approval ([docs/10-m7-evaluation-report.md](docs/10-m7-evaluation-report.md)); the console is redesigned (self-hosted fonts, calm clinical light theme, Hindi and English) and signs people in with Google against an admin-managed allow-list (D-051); **M8 deployment is live on AWS** (D-054).**

## Live demo

**https://43-205-22-59.sslip.io/ui/**: pick a synthetic persona, no account needed. It runs one small server in Mumbai in **demo mode with recorded model runs** (no live model calls, no spend), on synthetic data only. To keep costs low the server is **stopped when nobody is expected**, so if the link does not answer, it is asleep: it needs about two minutes to start. Named people can also sign in with Google (an admin adds them on the Access page). Details and the first-deploy findings: [docs/08-deployment.md](docs/08-deployment.md), D-054.

What exists: a hardened container image, a production Docker Compose stack with TLS, Terraform for AWS (one instance in Mumbai, encrypted storage, backups, alarms, audit), and CI/CD that builds, scans and signs the image and deploys it by digest after a human approval. What is left: the demo video, the M7 fixes, and real-world validation, which needs real data and a pilot partner that this repository does not have.

## Limits you should know about

- Data and policy rules are **synthetic**. Results say nothing about real facilities, and real policy would change approver rules and reserves.
- The scenario and attack authors are the same person who built the system and prompts. The hidden suite (fresh seed each run, independent oracle) reduces that bias for the rules; it does not remove it, since the oracle implements the same written spec.
- Public jailbreak corpora are generic; they do not target this system's tools. The domain-specific attacks do, but are hand-written.
- Language models are non-deterministic: live runs vary (see the 3-run tables). Safety rests on code that cannot be talked out of its checks, not on the model behaving.

## Reading order

| Read this | To learn |
|---|---|
| [docs/01-problem-understanding.md](docs/01-problem-understanding.md) | The task, the domain, the hard parts |
| [docs/02-requirements.md](docs/02-requirements.md) | Numbered requirements and the MVP slice |
| [docs/03-architecture-and-tech-stack.md](docs/03-architecture-and-tech-stack.md) | Architecture, state machine, stack options |
| [docs/04-development-plan.md](docs/04-development-plan.md) | Milestones, risks, definition of done |
| [docs/05-synthetic-data.md](docs/05-synthetic-data.md) | The synthetic district and how ground truth is verified |
| [docs/06-agent-evaluation.md](docs/06-agent-evaluation.md) | The hidden suite, what it found, what is not yet measured |
| [docs/07-stress-testing.md](docs/07-stress-testing.md) | Generated cases, attack corpus, latency and cost |
| [docs/08-deployment.md](docs/08-deployment.md) | Deploying to AWS, operating it, rolling back, restoring, the accepted risks |
| [docs/09-eval-framework-assessment.md](docs/09-eval-framework-assessment.md) | Source-level assessment of what the 90-case dataset can test |
| [docs/10-m7-evaluation-report.md](docs/10-m7-evaluation-report.md) | Baseline results, failures by cause, proposed fixes, what is needed before real data |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Every decision, why, alternatives, status |
| [docs/LEARNING.md](docs/LEARNING.md) | The "why" behind each practice |

## Security

See [SECURITY.md](SECURITY.md) for how to report a vulnerability and what the design promises.

## License

Apache-2.0. See [LICENSE](LICENSE).
