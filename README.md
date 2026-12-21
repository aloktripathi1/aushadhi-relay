# Aushadhi Relay

[![CI](https://github.com/aloktripathi1/aushadhi-relay/actions/workflows/ci.yml/badge.svg)](https://github.com/aloktripathi1/aushadhi-relay/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue)

**Medicine shortages, caught early and fixed by people.**
Aushadhi Relay is an agentic decision-support system for public health facilities. It spots a medicine running low, works out why, finds which nearby facility can safely give stock, proposes a transfer, and hands the decision to a named person. It then follows the transfer until the stock is received and keeps an audit record of every step.

**[Live demo](https://aushadhi-relay.vercel.app/)** (pick a demo role, no account needed; the server sleeps when idle, so allow two minutes if it does not answer)

[What the agent does](#what-the-agent-does) · [Safety model](#safety-model) · [Architecture](#architecture) · [Console](#the-console) · [Evidence](#evidence) · [Quick start](#quick-start) · [Status](#status-and-limits) · [Documentation](#documentation)

> Aushadhi Relay is operational supply-chain decision support, **not a clinical system**. It never approves a transfer on its own: a person with the right authority always decides. All data in this repository is simulated (no patient or facility records), and the policy rules are illustrative.

![Case page](docs/img/console-case.png)

---

## What the agent does

Initial setting: a district's public health facilities in Uttar Pradesh, India (the district in the demo is fictional).

### In one paragraph

A primary health centre (PHC) runs low on oral rehydration salts. Aushadhi Relay reads its stock and usage records, decides whether the shortage is real and how urgent it is, and calculates how many units are needed. An **Investigator** agent reads the records and field notes to explain why it happened. The rules find every facility that could give stock without harming its own patients. A **Planner** agent picks the best of those options, and an independent verifier re-checks the plan. A **Communicator** agent writes a short English and Hindi briefing for the approver. A named person approves, rejects or changes the plan. After approval the system tracks dispatch, transit and receipt, reminds people who are late, and closes the case only when what arrived matches the plan.

### Who does what

| Question | Who answers | How |
|---|---|---|
| Is this a real shortage? How urgent? How many units are needed? | **Code** | Deterministic rules on stock, usage, pack sizes and a policy file |
| Why did it happen? | **Investigator agent** | Reads records and field notes with read-only tools and cites what it read |
| Which facilities can give stock, and how much? | **Code** | Eligibility rules: usable stock only, enough shelf life, minus committed stock and the source's own reserve, rounded down to whole packs |
| Which option is best, given the field notes? | **Planner agent** | Chooses one option id from the list code already built |
| Is the plan valid? Who must approve it? | **Code** | An independent verifier re-computes the plan from raw records; an approver matrix names the role |
| What should the approver read? | **Communicator agent** | English and Hindi briefing; every number is checked against the plan |
| Approve, reject, modify, dispatch, receive, close | **A person, always** | Console or Field Chat, recorded under their name |
| Who is late, and who needs a reminder? | **Code (watchdog)** | Deadlines from the policy; reminders, then an alert to the district officer. It never decides anything |

### The case, step by step

1. **Detect.** A facility reports a shortage. Code checks it against the records, opens a case only if cover is at or under the threshold, computes days of cover from the latest stock readings and recent usage, sets urgency, and sizes the need to reach a 30-day target.
2. **Verify and triage.** If the evidence is suspect (stale readings, an unrecorded receipt, no readings or no usage data), the case first waits for the facility to confirm the shortage.
3. **Investigate.** The Investigator agent calls read-only tools (`get_assessment`, `get_stock`, `get_consumption`, `get_orders`, `get_notes`) in a loop of at most six model calls. It returns one cause (`demand_spike`, `delayed_replenishment`, `distribution_imbalance`, `record_error` or `unknown`), a confidence and up to four pieces of cited evidence. Code rejects any claim that cites evidence the agent did not read in that run.
4. **Source.** Code assesses every candidate facility and the district warehouse, counting only stock that is usable and has enough shelf life left at receipt, and keeps each source's own reserve.
5. **Plan.** Code builds up to five ranked options with exact quantities, batches, distances and transit times. The Planner agent picks one and must cite a fact or note if it departs from the default. It cannot change a quantity or invent a source.
6. **Verify.** An independent verifier re-checks the chosen option from scratch. If it fails, or any agent step fails, the rules-only plan is used and the fallback is recorded.
7. **Brief.** The Communicator agent writes the briefing. Code rejects it if any number differs from the plan.
8. **Approve.** The approver matrix names the role (see below). The case waits, with a deadline, for that person. They can approve, reject, modify or ask for more information. Approval needs an explicit confirmation in a dialog.
9. **Execute.** The source confirms dispatch and departure, the recipient confirms receipt, and each step has a deadline. If no vehicle is available, stock is found invalid or a load is lost, the case goes back to planning with the next verified option.
10. **Reconcile and close.** If the receipt matches the plan, the case resolves. If more arrived, or a different batch arrived, it is held for the district officer, who accepts or rejects it with a reason. If less arrived, it is replanned. If every option is exhausted, it escalates and only the officer can close it.

### The rules the demo uses

These come from a synthetic, labelled policy file (`synthetic-v1`) and are not real government rules.

| Rule | Value |
|---|---|
| Urgency | Critical under 3 days of cover, high under 7, medium under 14 |
| Shortage threshold | 7 days of cover |
| Target cover | 30 days |
| Source reserve | A source keeps 21 days of its own use (28 for a PHC) |
| Minimum shelf life at receipt | 60 days |
| Who approves | Over 5,000 units: district officer. Any draw on the district warehouse: store manager. CHC or district hospital to PHC: CHC medical officer. Otherwise: district officer |
| Time to approve | Critical 4 h, high 12 h, medium 24 h, low 48 h |
| After a deadline | Reminder, then an alert to the district officer, then a last "still waiting" alert |

### What the agent will not do

- It never approves, dispatches or closes a case.
- It never sets a quantity or decides who is eligible.
- It does not follow instructions written inside field notes.
- It does not treat its own output as a fact: everything it states is checked by code or shown to a person.

---

## Safety model

**The LLM proposes, code verifies, a person approves.**

- **Agents cannot approve, dispatch or close a case.** The state machine, a database constraint and tests all enforce it. A chaos suite feeds the agents garbage, invented option ids, outages and runaway tool loops ([`tests/test_agent_chaos.py`](tests/test_agent_chaos.py)).
- **Quantities and eligibility never come from a model.** The Planner can only choose among options the rules built and the verifier passed.
- **Every AI claim must cite evidence it read in the same run.** Uncited or invented references are rejected. Briefings with numbers that do not match the plan are rejected.
- **Field notes are untrusted data.** They are wrapped, dated and aged before a model sees them, and a note that tries to give orders is ignored.
- **If an agent fails, the rules take over, and the fallback is recorded.** The whole system works with agents switched off (`AGENTS_ENABLED=false`, the default).
- **Everything is replayable.** Cases are event-sourced and append-only, every model call is on a cost ledger, and agent runs record to cassettes so evaluation is free and deterministic.
- **Spending is capped.** A budget governor stops model calls at a set limit.

---

## Architecture

Colour key: green is deterministic code, indigo is an AI agent (advisory only), violet is a person.

### System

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

Every transition is a row in one table (`cases/machine.py`) that says which kind of actor may take it and, for people, which role. Agents appear on no row that approves, dispatches or closes, and a database constraint backs that up.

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

One small server on AWS in Mumbai, deployed by image digest after a person approves ([runbook](docs/08-deployment.md)).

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

### Code layout

| Folder | What it holds |
|---|---|
| `core/` | Deterministic rules: coverage, urgency, eligibility, quantities, options, root-cause heuristics, the independent verifier. No LLM, no I/O |
| `cases/` | State machine, event log, approver matrix, deadlines and watchdog, reconciliation, reporting |
| `agents/` | Investigator, Planner, Communicator; the bounded loop (native or LangGraph), read-only tools, schemas |
| `llm/` | OpenRouter client, budget governor, cost ledger, record and replay cassettes |
| `api/`, `auth/`, `web/` | FastAPI app, Google sign-in and roles, the dependency-free console |
| `chat/` | Field Chat messages and templates (English and Hindi) |
| `observability/` | Optional Langfuse tracing of agent runs |
| `db/`, `migrations/` | SQLAlchemy models, repositories, Alembic migrations |
| `synth/`, `evals/` | Simulated district and district-year, scenarios, generators, field simulator, evaluations and red-team |
| `deploy/` | Dockerfile, Compose, Caddy, ops scripts, Terraform |

Technical notes:

- **Agent loop:** at most 6 steps and 4 tool calls per step, strict JSON schemas, evidence-reference checks, one repair round, then fallback to the rules. The Investigator loop can optionally run as a LangGraph state graph (`AGENT_ENGINE=langgraph`, default `native`). Both engines share the same safety helpers, and tests check they behave the same. The case state machine, verifier and approval gate are not LangGraph.
- **Models:** OpenRouter behind logging, record and replay, a budget governor and a cost ledger. Primary model `anthropic/claude-haiku-5.5`, fallback `google/gemini-2.5-flash-lite`.

---

## The console

A dependency-free web console with no build step. Every server string is inserted as a text node, so record text cannot inject HTML. It follows the system light or dark setting, works on a phone, respects reduced motion, and switches between English and Hindi (interface and AI briefing). Press **Ctrl/Cmd+K** anywhere to search and jump.

| | |
|---|---|
| ![Sign in with demo roles](docs/img/console-signin.png) | ![Inbox](docs/img/console-inbox.png) |
| **Sign in:** pick a demo role. The first screen states that agents only advise. | **Inbox:** every case waiting on you, sorted by urgency and deadline, with days of cover and who is being waited on. |
| ![District overview](docs/img/console-overview.png) | ![Case in Hindi](docs/img/console-case-hindi.png) |
| **Overview:** what needs a person now, the district map, the watchdog and urgency bars. | **Case page in Hindi:** the same case with the interface and briefing in Hindi. |

- **Case page:** a decision bar at the top (urgency, state, units needed and proposed, who must approve, time left) with the actions you may take; the bilingual briefing; a stock-cover gauge; the transfer plan on a map with the checks code ran; "who decided what" for the rules, the verifier and the person; the safety checks; an **Agent activity** panel (cause, confidence, evidence the agent read, tool calls, a **Replay agent run** button); AI usage; and the append-only audit trail.
- **Safety in the interface:** approving or dispatching opens a confirmation that restates the transfer and requires you to tick "I have read the plan and I decide". Agents are always labelled advisory.
- **Field Chat:** a simulated WhatsApp-style channel in English and Hindi. A reply there is the same decision as a console button, recorded under your name.
- **Other screens:** All cases (list or board), Availability, Reports (recurring shortages, causes, time to approve and resolve) and an Access page where an admin manages who can sign in.

---

## Evidence

Everything runs on the simulated district, so these are regression suites and demonstrations, not proof of real-world performance. Each linked document says what it does not show.

| Evidence | Where |
|---|---|
| Rules-only baseline reproduces all 8 original answer keys; safety invariants are property-tested | `make eval`, [docs/05](docs/05-synthetic-data.md) |
| **Hidden suite:** fresh-seed boundary and edge cases scored by an independent exact-arithmetic oracle (26,000 cases across 40 seeds: 0 disagreements after fixing the 103 it first found), plus attack cases built to break the agents (live agent scores not yet run) | `make hidden`, [docs/06](docs/06-agent-evaluation.md) |
| **District-year simulation:** 31 facilities and 30 medicines run day by day with seasons, outbreaks, late and short supply, expiry and imperfect reports; the real core is scored against the physical truth on three seeds. Rules path only, no model yet | `make eval-year`, [docs/12](docs/12-district-year-evaluation.md) |
| Stress tests, live: 66 attack payloads (29 domain-specific, 37 public) with **0 unsafe outcomes**, 64 of 66 also keeping the right cause; 54 generated cases with **18 of 18 paraphrase-consistent** decisions; about 19 s and $0.0026 per case | [docs/07](docs/07-stress-testing.md) |
| Field simulator: seeded fault scripts (silent approver, rejection, stale source, no vehicle, lost load, short, over and wrong-batch receipts) against the real service and database, with invariants checked after every step | `tests/test_field_simulation.py` |
| Chaos tests: 40 seeded fault scripts against the safety invariants, under both loop engines | `tests/test_agent_chaos.py`, `tests/test_agent_graph.py` |
| Test suite: 1,284 tests, 90% line-coverage floor, `mypy --strict`, ruff | `make check`, `make cov` |
| Deployment rehearsal: the real deploy scripts run against a local registry and compose stack (deploy by digest, bad release rolls back, backup then restore), plus Terraform validation and a security scan, on every push | `deploy/scripts/smoke.sh` |

---

## Quick start

```bash
uv sync                     # install dependencies
make db-up                  # local PostgreSQL (or: docker compose up -d db)
make migrate                # apply the schema
make seed-demo              # load a simulated district with live cases
SIMULATED_NOW=<value printed by seed-demo> DEMO_MODE=true AGENTS_ENABLED=true LLM_MODE=replay make run
# open http://127.0.0.1:8000/ui/ and pick a demo role
```

`LLM_MODE=replay` plays back recorded agent runs for free, so the demo needs no API key. For live calls, set `OPENROUTER_API_KEY` in `.env` (copy `.env.example`; never commit keys) and use `LLM_MODE=record` or `live`.

| Command | What it does |
|---|---|
| `make check` | ruff + `mypy --strict` + the full test suite (the quality gate; needs Postgres) |
| `make cov` | tests with a coverage report |
| `make eval` | score the rules-only baseline against the answer keys (no LLM) |
| `make eval-agents` | score the agents from recorded cassettes (free, deterministic) |
| `make eval-year [SEED=7]` | simulate a district-year and score the rules against the physical truth (about 90 s, no LLM) |
| `make seed-year WEEK=31` | load one week of that simulated year to explore in the console |
| `make eval-relay` | run the 90-case evaluation dataset against the real case service |
| `make hidden` | the hidden suite (fresh seed, independent oracle) |
| `make e2e` | drive the console through a whole demo case in a headless browser (needs node and Playwright) |
| `deploy/scripts/smoke.sh` | rehearse a production deploy locally with Docker |

---

## Status and limits

**A working, deployed prototype on a simulated district. It is not ready for real operational use.**

| Area | State |
|---|---|
| Case engine, agents, console, Field Chat, watchdog | Built and tested |
| Sign-in | Google, against an admin-managed allow-list; demo personas in demo mode |
| Deployment | Live on AWS (Mumbai) in demo mode with recorded model runs, so there are no live model calls and no spend |
| Tracing | Optional Langfuse traces of agent runs, off by default, `shallow` or `full` ([docs/13](docs/13-langfuse-tracing.md)) |
| Evaluation | A 90-case relay dataset was baselined before a safety fix (a receipt that is over the plan or on the wrong batch no longer closes the case); a re-baseline is pending ([docs/10](docs/10-m7-evaluation-report.md)) |
| Real use | Not started. The plan is a shadow-mode pilot in one district, gated by [docs/11](docs/11-pilot-readiness.md) |

Limits you should know about:

- Data and policy rules are simulated. Results say nothing about real facilities, and real policy would change approver rules and reserves.
- The scenario and attack authors are the same person who built the system and prompts. The hidden suite reduces that bias for the rules but does not remove it, since its oracle implements the same written spec.
- Public jailbreak corpora are generic. The domain-specific attacks target this system's tools but are hand-written.
- Language models are non-deterministic, so live runs vary. Safety rests on code that cannot be talked out of its checks, not on the model behaving.
- The live address `aushadhi-relay.vercel.app` is only a forwarder (`vercel.json`) to the AWS server ([how](docs/08-deployment.md#a-vercelapp-address-d-064)). The data, sign-in and agents stay on AWS, and the address works only while that server is running.
- The demo server is stopped when nobody is expected, to keep costs low. If the link does not answer, give it about two minutes.

---

## Documentation

| Topic | Document |
|---|---|
| Problem, requirements, architecture, plan | [01](docs/01-problem-understanding.md), [02](docs/02-requirements.md), [03](docs/03-architecture-and-tech-stack.md), [04](docs/04-development-plan.md) |
| Simulated data and ground truth | [05](docs/05-synthetic-data.md) |
| Evaluation and stress testing | [06](docs/06-agent-evaluation.md), [07](docs/07-stress-testing.md), [09](docs/09-eval-framework-assessment.md), [10](docs/10-m7-evaluation-report.md), [12](docs/12-district-year-evaluation.md) |
| Deployment and operations | [08](docs/08-deployment.md) |
| Tracing | [13](docs/13-langfuse-tracing.md) |
| Pilot readiness | [11](docs/11-pilot-readiness.md) |
| Every decision, with reasons and alternatives | [DECISIONS.md](docs/DECISIONS.md) |
| Teaching notes | [LEARNING.md](docs/LEARNING.md) |
| Contributing and security | [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md) |

## License

Apache-2.0. See [LICENSE](LICENSE).
