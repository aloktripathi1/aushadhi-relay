# Aushadhi Relay

[![CI](https://github.com/aloktripathi1/aushadhi-relay/actions/workflows/ci.yml/badge.svg)](https://github.com/aloktripathi1/aushadhi-relay/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue)
![Data: synthetic only](https://img.shields.io/badge/data-synthetic%20only-orange)

**Medicine shortages, caught early and fixed by people.** An agentic decision-support system that investigates and resolves medicine shortages across a district's public health facilities (initial context: Uttar Pradesh, India). It works a case from detection through investigation, source discovery, feasibility checks, human approval, transfer tracking and verified receipt, and keeps an auditable record of every step.

**[Live demo](https://43-205-22-59.sslip.io/ui/)** (pick a synthetic persona, no account needed; the server sleeps when idle, so allow two minutes if it does not answer) · [Architecture](#architecture) · [Quick start](#quick-start) · [Decisions](docs/DECISIONS.md) · [Pilot readiness](docs/11-pilot-readiness.md)

> Aushadhi Relay is operational supply-chain decision support. It is **not** a clinical system. It never approves a transfer on its own: a named person with the right authority always decides. **All data in this repository is synthetic**, and the policy rules are invented and labelled as such.

![Case page](docs/img/console-case.png)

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

## Architecture

Three rules shape everything: **the LLM proposes, code verifies, a person approves** (D-003, D-006); **the case record is an append-only event log**, so any case can be replayed exactly (D-008, D-031); and **the system works with the agents switched off**, because the rules path is the fallback for every agent failure.

### System overview

Colour key in every diagram: green is deterministic code, indigo is an AI agent (advisory only), violet is a person.

```mermaid
flowchart TB
  PEOPLE["People<br/>in-charge, medical officer, store manager, district officer"]
  FRONT["Web console (English, Hindi) and Field Chat"]
  API["API and sign-in<br/>Google OIDC, roles, rate limits"]
  ENGINE["Case engine<br/>event-sourced state machine + watchdog"]
  CORE["Deterministic core<br/>shortage check, eligibility, quantities,<br/>options, independent verifier<br/>(no LLM, no I/O)"]
  AGENTS["Agents (bounded, advisory)<br/>Investigator, Planner, Communicator"]
  LLMC["LLM client<br/>budget governor, cost ledger, record and replay"]
  OR["OpenRouter, or recorded replay"]
  DB[("PostgreSQL<br/>case events, stock, consumption, call ledger")]

  PEOPLE --> FRONT --> API --> ENGINE
  ENGINE -->|"computes"| CORE
  ENGINE -->|"asks for advice"| AGENTS
  AGENTS -.->|"read-only tools"| CORE
  AGENTS --> LLMC --> OR
  ENGINE <-->|"append events"| DB
  CORE -.->|"reads"| DB

  classDef human fill:#f1eafe,stroke:#7c3aed,color:#2e1065
  classDef code fill:#e2f3ef,stroke:#0a6b5d,color:#04211c
  classDef ai fill:#eceafd,stroke:#4f46e5,color:#1e1b4b
  class PEOPLE human
  class CORE,ENGINE code
  class AGENTS,LLMC ai
```

### Case lifecycle

Every transition is a row in one table (`cases/machine.py`) that says which kind of actor may take it and, for people, which role. Agents appear on no row that approves, dispatches or closes; a database constraint backs that up. A receipt that does not match the plan is held for the district officer instead of closing the case (D-055).

```mermaid
flowchart LR
  subgraph U["1. Understand"]
    direction TB
    D(["Detected"]) --> TR["Triaged"] --> INV["Investigating"] --> SRC["Sourcing"] --> PL["Planning"]
  end
  AA{{"Awaiting approval<br/>HUMAN GATE"}}
  subgraph X["2. Execute"]
    direction TB
    AP["Approved"] --> DS["Dispatched"] --> IT["In transit"] --> RC["Received"] --> RE["Reconciled"]
  end
  RS(["Resolved"])
  HOLD{{"Held for the district officer<br/>HUMAN GATE"}}
  RP["Replanning"]
  ES["Escalated"]
  CU(["Closed: unresolved"])

  PL -->|"plan passes the independent verifier"| AA
  AA -->|"approve"| AP
  AA -->|"reject, modify, ask for info"| RP
  RE -->|"receipt matches the plan"| RS
  RE -->|"over, or wrong batch"| HOLD
  HOLD -->|"accept, with a reason"| RS
  HOLD -->|"reject, with a reason"| RP
  RE -->|"received less"| RP
  X -.->|"no transport, stock invalid, transit failed"| RP
  RP -->|"next verified option"| PL
  RP -->|"options exhausted"| ES
  SRC -.->|"no feasible source"| ES
  ES -->|"officer authorises closure"| CU

  classDef gate fill:#f1eafe,stroke:#7c3aed,stroke-width:2px,color:#2e1065
  classDef ok fill:#e1f5e8,stroke:#15803d,color:#14532d
  classDef warn fill:#fdf0d8,stroke:#9a5b00,color:#451a03
  class AA,HOLD gate
  class RS ok
  class RP,ES,CU warn
```

### Inside an agent run

Agents work inside a bounded loop and are checked by code at each step. Any failure sends the case down the rules-only path and the fallback is recorded.

```mermaid
flowchart LR
  A["Records and field notes<br/>(notes are untrusted data)"]
  B["<b>Investigator</b><br/>at most 6 model calls<br/>read-only tools"]
  C{"Code checks:<br/>strict schema,<br/>every evidence ref<br/>was read this run"}
  D["Cause, confidence,<br/>cited evidence"]
  O["Options built and ranked<br/>by code: quantities, expiry,<br/>reserves, eligibility"]
  F["<b>Planner</b><br/>picks one option id,<br/>cannot edit quantities"]
  G{"Independent<br/>verifier<br/>re-computes the plan"}
  H["<b>Communicator</b><br/>bilingual briefing,<br/>numbers checked"]
  R["Rules take over<br/>fallback is recorded"]
  P(["A person approves,<br/>rejects or modifies"])

  A --> B --> C
  C -->|"passes"| D --> F
  C -->|"fails twice<br/>(one repair round)"| R
  O --> F --> G
  G -->|"passes"| H --> P
  G -->|"fails"| R
  R -->|"rules-only plan"| P

  classDef code fill:#e2f3ef,stroke:#0a6b5d,color:#04211c
  classDef ai fill:#eceafd,stroke:#4f46e5,color:#1e1b4b
  classDef human fill:#f1eafe,stroke:#7c3aed,stroke-width:2px,color:#2e1065
  class O,C,G,R code
  class B,F,H,D ai
  class P human
```

### Where it runs

One small server on AWS in Mumbai, deployed by image digest after a human approves (D-043 to D-046, D-054). Runbook: [docs/08-deployment.md](docs/08-deployment.md).

```mermaid
flowchart TB
  subgraph GH["GitHub Actions on every push to main"]
    direction LR
    CI["CI: lint, types, parallel tests,<br/>browser end-to-end, secret scan,<br/>CodeQL, pip-audit, Terraform checks"] --> IMG["Image: build, scan,<br/>sign, push to GHCR"] --> APPROVE{{"Human approval"}}
  end

  APPROVE -->|"deploy by image digest<br/>through Systems Manager"| EC2

  subgraph AWS["AWS ap-south-1 (Mumbai)"]
    direction TB
    subgraph EC2["One t4g.small instance, no SSH port"]
      direction LR
      CADDY["Caddy<br/>TLS, security headers"] --> APPC["App container"] --> PG[("PostgreSQL<br/>container")]
    end
    PG --- EBS[("Encrypted EBS volume")]
    PG -->|"nightly, verified"| S3[("S3 backups")]
    EC2 -.-> OBS["CloudWatch alarms and budget alerts by email,<br/>CloudTrail, GuardDuty"]
  end

  USER(["Browser"]) -->|"HTTPS"| CADDY

  classDef human fill:#f1eafe,stroke:#7c3aed,color:#2e1065
  class APPROVE human
```

### Where things live

| Folder | What it holds |
|---|---|
| `core/` | Deterministic rules: coverage, urgency, eligibility, quantities, options, the independent verifier |
| `cases/` | State machine, event log, approvals matrix, deadlines and watchdog, reconciliation, reporting |
| `agents/` | Investigator, planner, communicator; the bounded loop (native or LangGraph), tools, schemas |
| `llm/` | OpenRouter client, budget governor, cost ledger, record and replay cassettes |
| `api/`, `auth/`, `web/` | FastAPI app, Google sign-in and roles, the dependency-free console |
| `chat/` | Field Chat messages and templates (English and Hindi) |
| `db/`, `migrations/` | SQLAlchemy models, repositories, Alembic migrations |
| `synth/`, `evals/` | Synthetic district, scenarios, generators, the field simulator, evaluations and red-team |
| `deploy/` | Dockerfile, Compose, Caddy, ops scripts, Terraform |

Details:

- **Deterministic core** (`core/`): coverage, urgency, source eligibility, transfer quantities, option ranking and the independent verifier. No LLM, no I/O.
- **Event-sourced case engine** (`cases/`): one handler per state, an append-only event log, a guard that no agent can approve, replay that reproduces any case exactly.
- **Agent layer** (`agents/`): a bounded tool loop (at most 6 steps, 4 tool calls per step), strict JSON schemas, evidence-reference checks, one repair round, and automatic fallback to the rules. The investigator's loop can optionally run as a **LangGraph** state graph (`AGENT_ENGINE=langgraph`, default `native`; D-042). Both engines share the same safety helpers and send identical requests, and tests check they behave the same. The case state machine, verifier and approval gate are not LangGraph.
- **LLM stack** (`llm/`): OpenRouter client behind logging, record/replay, a budget governor and a cost ledger. Primary model `anthropic/claude-haiku-5.5`, fallback `google/gemini-2.5-flash-lite`.
- **API and console** (`api/`, `web/`), **Field Chat** (`chat/`), **synthetic district, scenarios, generator and attack corpus** (`synth/`), **evaluations** (`evals/`).

More: [architecture and stack](docs/03-architecture-and-tech-stack.md) · [decision log](docs/DECISIONS.md) · [teaching notes](docs/LEARNING.md) · [contributing](CONTRIBUTING.md).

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
| **District-year simulation:** 31 facilities and 30 medicines run day by day with seasons, outbreaks, late and short supply, expiry and imperfect reports; the real core is scored against the physical truth (warning time, alert precision, cause, plan safety), on three seeds. The rules path only: no model involved yet | `make eval-year`, [docs/12-district-year-evaluation.md](docs/12-district-year-evaluation.md), D-059 |
| Eleven hand-written worked examples (`s01`-`s11`): fixtures, demo and recorded replays; **not** used as the measure of quality | `make eval-agents` (replay) |
| Stress tests, live: 66 attack payloads (29 domain-specific, 37 public) with **0 unsafe outcomes** and 64/66 also keeping the right cause; 54 generated cases with **18/18 paraphrase-consistent** decisions; about 19 s and $0.0026 per case | [docs/07-stress-testing.md](docs/07-stress-testing.md) |
| Field simulator: seeded fault scripts (silent approver, rejection, stale source, no vehicle, lost load, short, over and wrong-batch receipts, ...) against the real service and database, with invariants checked after every step and mutation checks proving they can fail (free) | `tests/test_field_simulation.py`, D-048 |
| Chaos tests: 40 seeded fault scripts against the safety invariants, under both loop engines (free) | `tests/test_agent_chaos.py`, `tests/test_agent_graph.py` |
| Test suite: 1,282 tests, line coverage floor 90%, `mypy --strict`, ruff | `make check`, `make cov` |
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
| `make eval-year [SEED=7]` | simulate a district-year and score the rules against the physical truth (about 90 s, no LLM) |
| `make seed-year WEEK=31` | load one week of that simulated year into the database to explore it in the console |
| `make eval-relay` | run the 90-case evaluation dataset against the real case service; reports in `eval-results/relay/` |
| `uv run python -m aushadhi_relay.evals stress --suite generated\|attacks --max-spend 0.9` | the stress suites (live; costs cents; `--max-spend` caps total ledger spend) |
| `make e2e` | drive the web console through the whole demo case in a headless browser (needs node + Playwright; skipped without them) |
| `make seed [SCENARIO=...]`, `make run` | load a scenario, start the API and console |
| `deploy/scripts/smoke.sh` | rehearse a production deploy locally with Docker (build, deploy by digest, rollback, backup, restore) |

## Status

**Honest summary: a working, deployed prototype on synthetic data. It is not ready for real operational use.**

| Area | State |
|---|---|
| Case engine, agents, console, Field Chat, watchdog | Built (M1 to M6) and tested: 1,282 tests |
| Evaluation (M7) | 90-case relay dataset baselined at 9 pass, 29 fail, 52 blocked, **before** the D-055 fix; a re-baseline is pending ([docs/10-m7-evaluation-report.md](docs/10-m7-evaluation-report.md)) |
| Safety fix D-055 | A receipt that is over the plan or on the wrong batch no longer closes the case; the district officer decides |
| Sign-in | Google, against an admin-managed allow-list; synthetic personas in demo mode (D-051) |
| Deployment | Live on AWS in demo mode with recorded model runs (D-054) |
| Pipeline | Parallel tests, optional LangGraph so the production image has no unfixed advisories (D-056) |
| Tracing | Optional Langfuse traces of agent runs, off by default, `shallow` or `full` (D-060, [docs/13](docs/13-langfuse-tracing.md)) |
| Realistic data | District-year simulator and scoring (D-059): the rules warn a week ahead for about a quarter of stock-outs and believe three in four wrong readings; no model measured yet ([docs/12](docs/12-district-year-evaluation.md)) |
| Real use | Not started. The plan is a shadow-mode pilot with one district, gated by [docs/11-pilot-readiness.md](docs/11-pilot-readiness.md) (D-057) |

## Live demo

**https://43-205-22-59.sslip.io/ui/**: pick a synthetic persona, no account needed. It runs one small server in Mumbai in **demo mode with recorded model runs** (no live model calls, no spend), on synthetic data only. To keep costs low the server is **stopped when nobody is expected**, so if the link does not answer, it is asleep: it needs about two minutes to start. Named people can also sign in with Google (an admin adds them on the Access page). Details and the first-deploy findings: [docs/08-deployment.md](docs/08-deployment.md), D-054.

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
| [docs/12-district-year-evaluation.md](docs/12-district-year-evaluation.md) | The simulated district-year: method, three-seed results, what it does and does not show |
| [docs/13-langfuse-tracing.md](docs/13-langfuse-tracing.md) | Optional Langfuse tracing: what a trace shows, `shallow` vs `full`, what is never sent |
| [docs/11-pilot-readiness.md](docs/11-pilot-readiness.md) | The gates before any real data: what code can close and what needs a partner |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Every decision, why, alternatives, status |
| [docs/LEARNING.md](docs/LEARNING.md) | The "why" behind each practice |

## Security

See [SECURITY.md](SECURITY.md) for how to report a vulnerability and what the design promises.

## License

Apache-2.0. See [LICENSE](LICENSE).
