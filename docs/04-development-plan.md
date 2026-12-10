# 04. Development Plan

> Status: Proposed v0.1.

## 1. Methodology

**Iterative, vertical-slice delivery with a docs-first start.** We are not doing a one-shot waterfall (requirements here are uncertain, and agent behaviour must be observed to be understood), and we are not "just coding". Each milestone produces something that runs end to end, however thin, plus updated docs and tests.

How this maps onto the classic SDLC:

| SDLC stage | Where it happens | Output |
|---|---|---|
| 1. Discovery / problem definition | **M0 (now)** | `01-problem-understanding.md` |
| 2. Requirements | **M0 (now)** | `02-requirements.md` |
| 3. Design (architecture, stack) | **M0 (now)**, revisited per milestone | `03-architecture-and-tech-stack.md`, `DECISIONS.md` |
| 4. Implementation | M1–M6 | Code, tests |
| 5. Verification / evaluation | Every milestone; concentrated in M7 | Tests, eval reports |
| 6. Deployment / pilot | After M7 (out of this plan) | Needs real-world access decisions |
| 7. Maintenance / learning | Ongoing | Updated docs, incident notes |

Size key: **S** ≈ a few focused sessions, **M** ≈ one to two weeks of part-time work, **L** ≈ several weeks. These are rough and will be re-estimated after M1.

## 2. Milestones

### M0. Foundations and decisions (DONE)  ·  S
- Repo initialised, docs written, decisions logged.
- **You decide** on the pending decisions (see `DECISIONS.md`).
- **Exit:** every *Proposed* decision moved to *Accepted* (or changed), and deliverables (demo video, hosted link) confirmed. ✔

### M1. Domain model and the synthetic world (DONE)  ·  M
- Project scaffold (uv, ruff, pytest, CI), Docker Compose Postgres, Alembic.
- Domain entities and schema (including `as_of`/`confidence` on stock).
- **Scenario generator:** a synthetic district + injected scenarios with ground truth.
- Sub-steps: **M1a** scaffold + domain entities + quality gate ✔ · **M1b** Postgres schema + migrations + repository layer ✔ · **M1c** synthetic world generator + 8 labelled scenarios with ground truth ✔ (see `docs/05-synthetic-data.md`).
- **Exit:** `make seed` produces a district; tests load it; ≥6 labelled scenarios exist.

### M2. Deterministic core and the rules-based baseline (DONE)  ·  M
- Coverage, urgency, source eligibility, transfer quantity, option ranking, plan verifier.
- Property tests for invariants (never below source reserve, no expired batch, pack multiples).
- A CLI: given a shortage, print a ranked plan **with no LLM**. This is **baseline B2**.
- **Exit:** baseline plans pass the verifier on all scenarios; metrics runner exists. **Met:** 8/8 scenarios, 0 false alarms in 700 healthy cases (`make eval`).

### M3. Case engine, audit and human gates (DONE)  ·  M
- Case state machine, append-only event log, policy engine (synthetic approval matrix), approval API, fake notifier.
- Roles and authentication (simple at first).
- **Thin web console** (case list, timeline with evidence, approval inbox) so every later milestone is demo-able (D-014).
- **Field Chat** v0: mobile-first chat with structured quick-reply messages, rendered from bilingual (Hindi/English) templates (D-018, D-020).
- **Exit:** a scripted run drives a case from DETECTED to RESOLVED with humans simulated by test calls; history reconstructable from events; **agent-side approval is impossible** (tested).
- **Progress:** M3a DONE (state machine, event log with append-only trigger, approver matrix, orchestrator, DB adapter; exit criteria above met at the service level). M3b DONE (FastAPI, signed-token auth with synthetic personas, inbox, actions, detect). M3c DONE (Field Chat outbox with bilingual templates and quick replies, thin web console at `/ui`; `make run`).

### M4. Agentic layer (DONE)  ·  L
- `LLMClient` interface + logging. Investigator, Planner, Communicator as bounded tool-use loops with structured output.
- Prompt-injection and hallucination guards; verifier gates every proposal.
- Compare to B2 on the scenario suite.
- **Budget ledger** and hard cap in `LLMClient`; cassette recorder/replayer; model-qualification test (D-017, D-019). Total live-LLM spend for the whole project must stay ≤ $4.
- **Exit:** evidence-linked investigations; agent plans pass verifier; measured delta vs. baseline recorded in `evals/`.
- **Progress:** M4a DONE (LLM layer, ledger, cassettes, qualification, D-037). M4b DONE (field notes and scenarios s09-s11, agent runtime, investigator/planner/communicator, `ANNOTATE` action, `AutomationHooks`, console panel, D-038; tested with a scripted model). M4c DONE (live recording within the $2 cap, 42 checked-in cassettes, `evals agents`, replay test in CI, results in `docs/06-agent-evaluation.md`, D-039).

### M5. Execution, exceptions, replanning (DONE)  ·  M
- Dispatch/transit/receipt simulation, reconciliation, delay detection.
- Failure paths: rejection, stale source stock, transport unavailable, quantity mismatch, escalation, authorised closure.
- **Exit:** failure-injection scenarios recover; cases cannot silently stall.
- **Progress:** DONE (D-048). Service levels and a pure `deadline_for`; watchdog sweep (reminders, officer alert, pre-dispatch and periodic re-check of approved plans); dispatch details with vehicle and ETA; per-batch reconciliation with partial credit on a short receipt; transport-unavailable; escalated cases reopen when a verified option appears; a seeded field simulator (14 fault types, invariants after every step, mutation-checked).
- **Pre-deployment hardening (done):** stress suites and chaos tests (`07-stress-testing.md`), an agentic console (pipeline, agent activity, option comparison, AI usage, overview), one-handler-per-state refactor of the case engine, coverage gate (97%, floor 90%), README and CONTRIBUTING rewrite.

### M6. Product UI and reporting (DONE)  ·  M
- Polish the console into the React product UI: case board, case timeline with evidence, approval inbox, facility availability view, basic recurring-shortage report.
- **Exit:** a coordinator can run the demo case without the API docs.
- **Progress:** DONE (D-049: the console stays framework-free instead of React). Case board, waiting-on banner, evidence timeline, reconciliation card, availability view, recurring-shortage report, guided demo; headless-browser test runs the whole case through the screen.

### M7. Evaluation, safety hardening, pilot readiness  ·  M
- Full scenario suite with metrics from `02-requirements.md §4`.
- Red-team: prompt injection via documents, attempts to self-approve, malformed inputs.
- Documentation, runbook, and an explicit "what is required to touch real data" checklist.
- **Exit:** metrics report vs. baselines; zero unauthorised actions across suite.
- **Status:** harness and baseline done (D-050, `docs/10-m7-evaluation-report.md`); fixes to the failures it found, a live-model run and the pilot protocol wait on owner approval and an OpenRouter key.

### M8. Deployment and demo package  ·  M
- Containerised build, CI/CD, **AWS deployment** (D-024: single-instance Docker Compose + Caddy HTTPS first, IaC if time allows), authentication, secrets, backups, an **AWS Budgets alarm**, basic monitoring and a cost view for LLM spend.
- **Demo mode** on the public deployment (recorded runs, rate limits, no live spend); live mode behind a toggle with its own tiny cap.
- Scripted demo run (automatable with Playwright) → demo video; one-page architecture, results summary, honest limitations. Public README, licence, secret scan.
- **Real-data readiness checklist:** what must be true (access, permissions, validated rules, domain review, security review) before touching live data. Deployment with *synthetic* data is straightforward; deployment with *real* data is a separate gate.
- **Exit:** a stranger can open the hosted link and run a full case; repo builds from scratch in one command.

## 3. Risk register

| ID | Risk | Likelihood | Impact | Mitigation | Milestone |
|---|---|---|---|---|---|
| R1 | Synthetic data makes the system look better than it is | High | High | Defect injection, baselines, honest reporting of limits | M1, M7 |
| R2 | Wrong or invented domain rules (approvals, limits) | High | High | Policy as labelled-synthetic data; domain reviewer before any real use | M3 |
| R3 | LLM hallucinated numbers or facts | Medium | High | Deterministic quantities, schema-validated outputs, verifier | M2, M4 |
| R4 | Prompt injection via records/documents | Medium | High | Untrusted-data handling, tool restrictions, red-team | M4, M7 |
| R5 | Scope creep (building a full inventory system) | High | Medium | MVP slice, "Won't" list, adapter boundary | All |
| R6 | LLM cost/latency growth | Medium | Medium | Bounded loops, cheaper model per role, caching, call logging | M4 |
| R7 | Agent framework lock-in | Low | Medium | Own thin orchestration behind interfaces | M3, M4 |
| R8 | Unable to deploy due to data-residency constraints | Medium | High | Swappable `LLMClient`, minimal prompts, early awareness | M4, M7 |
| R9 | Over-autonomy erodes trust | Medium | High | Permission matrix, human gates, explainability | M3 |
| R10 | Tool-calling/structured-output quality varies across OpenRouter models and providers | High | Medium | `require_parameters`, model-qualification test, per-role model config, cassettes (D-013, D-017) | M4 |
| R11 | Plan size vs. available time (no fixed date, but demo video + hosted link are mandatory) | Medium | High | Pre-agreed *minimum winning cut* (M1–M4 core + thin console + eval report); deployment is done early in a basic form, then improved | All |
| R13 | $4 LLM budget exhausted (by evals, experiments, or public traffic) | Medium | High | Key-level credit limit, in-app ledger and hard cap, cassettes, demo mode, cheap models, small prompts (D-019) | M4, M8 |
| R14 | Public repo or demo leaks secrets or abuses cost | Low | High | `.env` ignored, secret scan in CI, demo mode default, rate limits | M1, M8 |
| R12 | Gap between synthetic and real rules/data undermines deployment claims | High | High | Label provenance everywhere; prove rule-set-agnostic enforcement; real-data readiness checklist | M7, M8 |

## 4. Definition of Done (per milestone)

1. Code merged with passing CI (lint, types, tests).
2. New behaviour has tests; new invariants have property tests where sensible.
3. Requirements covered are marked in a traceability table.
4. `DECISIONS.md` updated for any decision made; `LEARNING.md` has the concept notes.
5. Docs reflect reality (architecture drift fixed).
6. Demo script for the milestone works from a clean checkout.

## 5. Engineering conventions (proposed)

- **Branching:** `main` is always green; work on short-lived branches; small PRs.
- **Commits:** Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`, `refactor:`, `chore:`).
- **Typing and style:** type hints everywhere in `core/` and `domain/`; `ruff` for lint/format.
- **Config:** environment variables via a settings class; `.env.example` committed, `.env` never.
- **Time:** all timestamps UTC; "now" is injected (never `datetime.now()` in core logic) so tests and simulations are deterministic.

## 6. Competition track (what makes this entry hard to beat)

Many entries will show a chatbot over inventory data. We differentiate on things that are verifiable:

| Differentiator | Evidence we will show | Milestone |
|---|---|---|
| Resolves, not just reports | End-to-end case through receipt and reconciliation | M3–M5 |
| Measured, not asserted | Scenario-suite results vs. a rules baseline and a manual estimate | M2, M4, M7 |
| Safe by construction | Red-team report; zero unauthorised actions; agent has no approve capability | M3, M7 |
| Explainable | Each recommendation shows evidence, the rule applied, and the arithmetic | M3–M6 |
| Handles failure | Failure-injection scenarios (rejection, stale stock, delay) recover automatically | M5 |
| Deployable | Hosted staging, one-command build, secrets handling, cost visibility | M8 |
| Honest | A clear limitations and real-data-readiness statement | M7–M8 |

**Minimum winning cut** (if time runs out): M1 + M2 + M3 + M4 core + thin console + evaluation report. Anything else is bonus.

## 7. What happens right after M0

Once you confirm or change the pending decisions, the next concrete steps are:
1. Scaffold the project (M1 start): `uv init`, package layout, CI, Docker Compose, `.env.example` (with `OPENROUTER_API_KEY` placeholder).
2. Write the first domain entities and the synthetic world generator.
3. Write the first scenario ("PHC running low, CHC has surplus") end to end as a failing test, then build toward it.
