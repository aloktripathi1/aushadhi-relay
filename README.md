# Aushadhi Relay

An agentic decision-support and coordination system that **investigates and resolves medicine shortages** across public healthcare facilities (initial context: district-level supply network, Uttar Pradesh, India).

It does not just say *"stock is low"*. It works a shortage case from detection through investigation, source discovery, feasibility checks, human approval, transfer tracking, and verified receipt, and it keeps an auditable record of every step.

> Aushadhi Relay is an operational supply-chain decision-support system. It is **not** a clinical system. It never approves transfers on its own. Humans with authority always decide.

## Status

**Phase: Build, milestone M5 (execution and exceptions).** M4 is complete: an audited, budget-capped OpenRouter layer with recorded replays; three bounded agents (investigator, planner, communicator) that explain, choose among already-verified options and draft bilingual briefings, with evidence checks, injection tests and automatic fallback to the rules (opt-in via `AGENTS_ENABLED=true`); on 11 synthetic scenarios they match the rules baseline and fix the two cases it misses, replayable for free with `make eval-agents` (see `docs/06-agent-evaluation.md`, including its limits). M3 is complete: cases are event-sourced state machines with an append-only audit log and an approver matrix; agents cannot approve (enforced in code, tests and the database); there is an HTTP API, a bilingual Field Chat and a web console (`make seed SCENARIO=s01-clean-transfer && make run`, then open http://127.0.0.1:8000). M2 is complete: a rules-only planner (no LLM) reproduces all 8 scenario answer keys, an independent verifier guards every plan, and a property-tested safety invariant holds. Try it: `uv run python -m aushadhi_relay.evals plan s03-stale-source` or `make eval`. M1 (domain model, Postgres layer, synthetic district) is complete. Discovery and design (M0) are complete; all architectural decisions are logged and accepted in `docs/DECISIONS.md`.

## Quick start (development)

```bash
uv sync                    # install dependencies
make db-up                 # local PostgreSQL (or: docker compose up -d db)
make migrate               # apply the schema
make seed SCENARIO=s04-near-expiry   # load a synthetic scenario (omit SCENARIO for the baseline)
make check                 # lint + strict types + tests (the quality gate)
make eval                  # score the rules-only baseline against the answer keys
make run                   # API + web console on http://127.0.0.1:8000 (demo sign-in)
```

Copy `.env.example` to `.env` for local settings. Never commit real keys.

## Where to start reading

| Read this | To learn |
|---|---|
| [docs/01-problem-understanding.md](docs/01-problem-understanding.md) | What the task actually is, the domain, the hard parts |
| [docs/02-requirements.md](docs/02-requirements.md) | Numbered functional and non-functional requirements, MVP slice |
| [docs/03-architecture-and-tech-stack.md](docs/03-architecture-and-tech-stack.md) | Proposed architecture, case state machine, stack options |
| [docs/04-development-plan.md](docs/04-development-plan.md) | Milestones M0–M7, risks, definition of done |
| [docs/05-synthetic-data.md](docs/05-synthetic-data.md) | The synthetic district, the 8 scenarios, how ground truth is verified, known limits |
| [docs/DECISIONS.md](docs/DECISIONS.md) | **Decision log**: every decision, why, alternatives, status |
| [docs/LEARNING.md](docs/LEARNING.md) | **Teaching notes**: the "why" behind each practice we use |

## Working agreements

- Docs first, then code. Each milestone ends with updated docs.
- Every non-trivial decision goes in `docs/DECISIONS.md` *before* it is built.
- Every concept worth understanding gets a note in `docs/LEARNING.md`.
- No real patient data. No claims of integration with government systems without verified access.

## License

Apache-2.0. See [LICENSE](LICENSE). All data in this repository is **synthetic**; policy rules are invented and labelled as such.
