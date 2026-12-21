# Decision Log

Every meaningful decision is recorded here: **what we chose, why, what else we considered, and what would make us revisit it.** This is a lightweight form of *Architecture Decision Records (ADRs)*. See `LEARNING.md` → Lesson 6 for why we do this.

**Status values:** `Accepted` (settled), `Proposed` (my recommendation, awaiting your confirmation), `Superseded` (replaced; keep for history), `Rejected`.

## Index

| ID | Decision | Status |
|---|---|---|
| D-001 | Docs-first SDLC with a decision log and learning notes | Accepted |
| D-002 | Initial scope: district-level, one vertical slice (MVP) | Accepted |
| D-003 | Humans always authorise consequential actions; agent can never approve | Accepted |
| D-004 | Operational decision-support only, no clinical functions | Accepted |
| D-005 | Uncertainty and evidence are first-class data | Accepted |
| D-006 | Deterministic core, LLM at the edges | Accepted |
| D-007 | Synthetic data behind adapter interfaces | Accepted |
| D-008 | Case = explicit, durable state machine with append-only events | Accepted |
| D-009 | Build a rules-based baseline before the agent | Accepted |
| D-010 | Python + FastAPI + Pydantic | Accepted |
| D-011 | PostgreSQL (+ SQLAlchemy/Alembic) | Accepted |
| D-012 | Own thin orchestration, not an agent framework (for now) | Accepted |
| D-013 | All LLM access via an `LLMClient` interface, backed by OpenRouter; model per role configurable | Accepted |
| D-014 | Thin console from M3, polished React UI at M6 | Accepted (stack revised by D-049) |
| D-015 | Product ambition: competition-grade and deployment-bound | Accepted |
| D-016 | Synthetic, clearly-labelled policy rules; validate on real data later | Accepted |
| D-017 | Record/replay LLM cassettes and a model-qualification test | Accepted |
| D-018 | "Field Chat": simulated WhatsApp-style, mobile-first channel for facility staff | Accepted |
| D-019 | LLM budget governance: $4 hard cap, budget ledger, demo mode | Accepted |
| D-020 | Hindi + English outward messages; facts only ever come from structured data | Accepted |
| D-021 | Deliverables: public repo, deployed link, demo video | Accepted |
| D-022 | Tooling: uv, ruff, mypy, pytest + hypothesis, Makefile, GitHub Actions | Accepted |
| D-023 | Licence: Apache-2.0 | Accepted |
| D-024 | Hosting on AWS (credits); start with a single-instance Docker Compose deployment | Accepted (approach), details at M8 |
| D-025 | Scenarios: hand-authored ground truth, cross-checked by an independent oracle | Accepted |
| D-026 | Add `ProcurementRecord` to the domain; generator lives in `src/aushadhi_relay/synth` | Accepted |

---

## D-001. Docs-first SDLC with a decision log and learning notes
- **Status:** Accepted · 2026-12-06
- **Context:** You asked to follow the standard SDLC and to record the *why* of decisions and teach along the way.
- **Decision:** Start with problem understanding → requirements → architecture/stack → plan, all as files in `docs/`, before writing code. Keep `DECISIONS.md` (this file) and `LEARNING.md`.
- **Alternatives:** Start coding a prototype and document later (faster to first demo, but decisions get lost and requirements drift).
- **Consequences:** A few sessions with no running code. In exchange, fewer rewrites and a record we can show reviewers.
- **Revisit if:** docs become stale or slow us down. Then trim, don't abandon.

## D-002. Initial scope: district-level, one vertical slice (MVP)
- **Status:** Accepted · 2026-12-06 (follows the brief §9)
- **Decision:** Model one district network (1 warehouse, ~5 CHCs, ~25 PHCs, ~30 medicines). Deliver one end-to-end case with two failure paths first (see requirements §5).
- **Alternatives:** Build each capability fully, layer by layer (risks integration surprises late).
- **Consequences:** Breadth-first thin slice; some "Should" items wait.
- **Revisit if:** the slice proves too thin to demonstrate value.

## D-003. Humans always authorise consequential actions; agent can never approve
- **Status:** Accepted · 2026-12-06 (follows the brief §10–11)
- **Decision:** Approvals, dispatch authorisation, receipt confirmation, and closure-as-unresolved are human-only. This is enforced **in code paths** (the agent has no tool that can do them), not only in prompts. Tested in M3.
- **Alternatives:** Autonomous approval within low-risk limits (explicitly out of scope).
- **Consequences:** Slower than full automation, but compliant and trustworthy.

## D-004. Operational decision-support only, no clinical functions
- **Status:** Accepted · 2026-12-06 (brief §10)
- **Decision:** No patient data, no prescribing or patient-prioritisation features. Schema contains no patient fields.

## D-005. Uncertainty and evidence are first-class data
- **Status:** Accepted · 2026-12-06 (brief §11)
- **Decision:** Every fact carries `source`, `as_of`, `confidence`. Every claim in a recommendation references evidence IDs. Missing data is represented explicitly and surfaced.
- **Consequences:** More fields and plumbing everywhere; unavoidable for auditability.

## D-006. Deterministic core, LLM at the edges
- **Status:** Accepted · 2026-12-06 (you: "accept all")
- **Context:** Quantities, expiry checks and approver selection must be exactly right and testable.
- **Decision:** All arithmetic, eligibility and policy decisions are deterministic, pure functions. The LLM reads unstructured material, hypothesises causes, compares options in language, and drafts text. Its output is schema-validated and re-verified by code.
- **Alternatives:** (a) LLM does everything via tool calls and free text (simpler to build, impossible to trust or test); (b) no LLM at all (safe, but cannot investigate messy evidence or explain well).
- **Consequences:** Two kinds of code to maintain; much higher confidence.
- **Revisit if:** the baseline matches the agent on every metric, which would mean the LLM is not adding value.

## D-007. Synthetic data behind adapter interfaces
- **Status:** Accepted · 2026-12-06 (you: "accept all")
- **Context:** We have no verified access to DVDMS/e-Aushadhi; the brief forbids claiming integration without it.
- **Decision:** Build a scenario generator with injected defects and ground truth; hide it behind data-adapter interfaces so a real adapter can replace it later.
- **Alternatives:** Hand-written fixtures (too small, no ground-truth eval); scrape public data (unlikely to exist at needed granularity).
- **Consequences:** Honest limits on real-world claims; generator doubles as test bed and eval set.

## D-008. Case = explicit, durable state machine with append-only events
- **Status:** Accepted · 2026-12-06 (you: "accept all")
- **Decision:** States and transitions as in architecture §4. Every transition appends an immutable event. Current state is derivable from events.
- **Alternatives:** Let an LLM agent hold state in its conversation memory (loses state on restart, unauditable); event-sourcing framework (heavy).
- **Consequences:** Upfront design effort; restartable, auditable cases.

## D-009. Build a rules-based baseline before the agent
- **Status:** Accepted · 2026-12-06 (you: "accept all")
- **Context:** The brief says success must be measured against rule-based baselines.
- **Decision:** M2 builds a no-LLM planner (baseline B2). The agent must beat it on defined metrics.
- **Consequences:** The "agent" arrives later (M4), but we will know whether it is worth having.

## D-010. Python + FastAPI + Pydantic
- **Status:** Accepted · 2026-12-06 (you confirmed Python is comfortable)
- **Decision:** Python 3.13 with FastAPI. Pydantic models are shared between API validation and LLM structured output.
- **Alternatives:** TypeScript/Node (single-language stack), Django.

## D-011. PostgreSQL (+ SQLAlchemy 2 / Alembic)
- **Status:** Accepted · 2026-12-06 (you: "accept all")
- **Decision:** Postgres 16 from day one, via Docker Compose. JSONB for event payloads/evidence; `pgvector` later for retrieval.
- **Alternatives:** SQLite for speed of start (no concurrency, no pgvector), MongoDB (weaker integrity guarantees for an audit-heavy domain).

## D-012. Own thin orchestration, not an agent framework (for now)
- **Status:** Accepted · 2026-12-06 (you: "accept all")
- **Decision:** Explicit state machine + bounded tool-use loops using the LLM SDK directly; background jobs in a Postgres table with a small worker.
- **Alternatives:** LangGraph (checkpointing and graphs built in), Temporal (best-in-class durable workflows, heavy to run), Celery.
- **Consequences:** We write more plumbing but understand every line and keep full audit control.
- **Revisit if:** timers, retries, and human-wait logic become painful. Temporal is the likely upgrade.

## D-013. All LLM access via an `LLMClient` interface, backed by OpenRouter
- **Status:** Accepted · 2026-12-06 (provider chosen by you: you hold an OpenRouter key, not an Anthropic key)
- **Context:** OpenRouter is an OpenAI-compatible gateway to many models. Checked against its docs: it supports **tool calling** (OpenAI request shape), **structured outputs** (`json_schema`), and per-request **provider routing controls**: `require_parameters` (only route to providers that honour *all* our parameters), `data_collection: "deny"` (skip providers that may store data), and `zdr` (zero-data-retention endpoints only).
- **Decision:**
  1. Our code depends only on our own `LLMClient` interface. One implementation speaks OpenRouter's chat-completions API; another is a scripted mock for tests.
  2. Every request sets `require_parameters: true` and `data_collection: "deny"` by default (ZDR configurable). This protects reliability (no silent downgrade to a provider that ignores tools/schema) and privacy.
  3. Each role (Investigator, Planner, Communicator) has its own configurable model ID and step limit. Every call is logged to `LLMCall`.
  4. We use only the common denominator (tools + JSON-schema output), avoiding vendor-specific features, so models can be swapped by config.
  5. The API key lives only in `.env` / the deployment secret store. It is never committed and never pasted into chat.
- **Alternatives:** Anthropic SDK directly (not available to you); LiteLLM/LangChain as the abstraction (extra dependency we don't need yet); self-hosted open model (kept possible by the interface).
- **Consequences:** Model flexibility and cost control; but tool/structured-output reliability **varies by model and provider**, so we must test it (see D-017). The *models* for each role are decided by measurement at M4, not now.
- **Environment note:** this cloud sandbox currently cannot reach `openrouter.ai` (network policy). Live LLM runs need that host allowed (or running locally). Not a blocker before M4.

## D-014. Thin console from M3, polished React UI at M6
- **Status:** Accepted · 2026-12-06 (you: "accept all") (revised after you said this is a competition and deployment-bound project)
- **Context:** Originally I deferred all UI to M6. For a competition, an agent that can't be *seen* working is a weak entry, and a late UI is a late-discovered risk.
- **Decision:** At M3 build a deliberately thin web console (case list, case timeline with evidence, approval inbox). It makes every later milestone demo-able. M6 turns it into the polished product UI (React + Vite + TypeScript).
- **Alternatives:** CLI + Swagger only until M6 (less work early, riskier demo); Streamlit/HTMX (fast, but weak for role-based approval flows).
- **Consequences:** Some UI work moves earlier; the API contract gets exercised sooner.

## D-015. Product ambition: competition-grade and deployment-bound
- **Status:** Accepted · 2026-12-06 (your answer to Q1)
- **Context:** Portfolio plus a high-stakes, highly competitive hackathon, intended to head to deployment.
- **Decision:** We optimise for the things competitors usually skip and judges can verify:
  1. **Measured results** against baselines on a published scenario suite (not a demo).
  2. **A safety story we can demonstrate**: red-team results, zero unauthorised actions, enforced human gates.
  3. **A live, understandable demo**: a case timeline where each recommendation shows its evidence, rule and arithmetic.
  4. **Deployability**: containerised, CI, secrets handling, a hosted staging environment (new milestone M8).
  5. **Honest limits**: a clear "validated on synthetic data only; what real-data validation needs" statement.
- **Consequences:** More rigor and some extra milestones. We cut features before cutting evaluation or safety.
- **Revisit if:** the deadline (Q5) forces a smaller MVP; then we shrink *scope*, never the evidence.

## D-016. Synthetic, clearly-labelled policy rules; validate on real data later
- **Status:** Accepted · 2026-12-06 (your answer to Q2)
- **Decision:** Approval matrices, limits and thresholds are invented but *plausible*, stored as versioned data files, each tagged `provenance: synthetic`. The UI and reports show this label. Real rules replace them later with no code change (NFR-CFG-01).
- **Consequences:** We can never claim compliance with real UP rules. We *can* claim the system **enforces whatever rule set it is given**, and we prove that by testing with several different rule sets.
- **Revisit when:** any real SOP or domain reviewer becomes available. That is a milestone-level event.

## D-017. Record/replay LLM cassettes and a model-qualification test
- **Status:** Accepted · 2026-12-06 (you: "accept all")
- **Context:** LLM calls are slow, cost money, and are non-deterministic; evaluations must be reproducible; and model/provider capability varies on OpenRouter.
- **Decision:**
  1. **Cassettes:** in tests and evals, LLM responses are recorded once and replayed, so CI is free, fast and deterministic. Live runs are an explicit opt-in.
  2. **Model qualification:** before a model is allowed for a role, it must pass a small fixed test: valid tool calls, schema-valid outputs, refuses injected instructions in documents, doesn't invent numbers. Results are saved in `evals/`.
- **Alternatives:** Hit the live API in tests (flaky, costly); only mock (never learns real model behaviour).

---

## D-018. "Field Chat": simulated WhatsApp-style, mobile-first channel for facility staff
- **Status:** Accepted · 2026-12-06 (you delegated the choice to me)
- **Context:** The people who must confirm stock or receipt (pharmacists at PHCs/CHCs) are field staff, likely on phones with patchy connectivity, and in India WhatsApp is the default workplace channel. But the real WhatsApp Business API needs business verification and per-message fees, and a judge clicking a public link must see it work immediately.
- **Decision:**
  1. Build a **chat-style, mobile-first UI** inside our web app. Each role gets a conversation with "Relay". Messages are **structured with quick-reply buttons** (e.g. *Confirm stock 400 / Cannot confirm / Enter other quantity*, *Received in full / Received partially*), so replies are machine-readable and need no LLM to parse.
  2. Put it behind the `Notifier` / `Channel` adapter. A Telegram-bot adapter (free, real) is a stretch goal; real WhatsApp is documented as the production path.
  3. The desk-side coordinator and approvers use the fuller web console (case board, evidence, approvals).
- **Why not just a free-text chatbot:** free text makes replies ambiguous, costs LLM tokens and adds failure modes. Buttons are cheaper, safer and faster on bad networks.
- **Why not real WhatsApp now:** verification delay, cost, and an un-demoable public link. The adapter keeps it a swap, not a rewrite.
- **Consequences:** One more UI surface, but it is the strongest "this fits real field workflow" signal in the demo.

## D-019. LLM budget governance: $4 hard cap, budget ledger, demo mode
- **Status:** Accepted · 2026-12-06 (your budget: $3–4 max)
- **Context:** A public hosted demo can be hammered by judges or bots; evals can loop; model experiments add up. We treat **$4 as a total project cap** until you say otherwise.
- **Decision:**
  1. **Defence in depth:** (a) set a credit limit on the OpenRouter key itself in its dashboard; (b) an in-app **budget ledger** records every call's tokens and cost, and `LLMClient` **refuses** calls once the cap is reached; (c) per-case and per-role token ceilings and step limits.
  2. **Design to need few tokens:** the deterministic core does the heavy lifting (D-006); LLM calls carry compact structured evidence, not raw tables; cheap models for most roles; a stronger model only where measurement shows it pays.
  3. **Demo mode is the default on the public deployment:** it serves recorded cassettes (D-017) of real runs, so visitors see genuine agent behaviour at zero cost. **Live mode** is available only behind a toggle with its own tiny daily cap and rate limits.
  4. **Evaluation uses cassettes**; live eval runs are rare, planned and budgeted.
- **Alternatives:** Free `:free` models only (rate-limited, and tool-calling quality is uncertain; they remain candidates for cheap roles after qualification); no cap (unacceptable).
- **Consequences:** More infrastructure early (ledger, cassettes), but it makes the public demo safe and the evaluation reproducible.

## D-020. Hindi + English outward messages; facts only ever come from structured data
- **Status:** Accepted · 2026-12-06 (you said yes to Hindi)
- **Context:** Messages go to staff in UP; Hindi matters. Risk: an LLM translating "send 400 units of Paracetamol 500mg to PHC-7" might mangle a number or a medicine name.
- **Decision:** Outward messages are rendered from **templates with placeholders**; quantities, medicine names, dates and facility names are inserted **from structured data**, never generated or translated by the LLM. The LLM may write only the surrounding explanatory prose, and a **post-check** verifies that every number/identifier in the output exists in the source data. Internal logs and audit records stay in English (canonical); user-facing text is rendered in the user's preferred language.
- **Consequences:** Hindi is cheap and safe; also a clean example of "LLM proposes, code verifies".

## D-021. Deliverables: public repo, deployed link, demo video
- **Status:** Accepted · 2026-12-06 (your answers 1 and 5)
- **Decision:** The repo will be public, so: no secrets ever (`.env` git-ignored, secret scanning in CI), an open-source licence chosen before first push, synthetic data only, and a README that leads with the problem, results and honest limits. Deployed link in **demo mode** by default (D-019). The demo video is scripted; I will help automate a repeatable demo run (Playwright can record it) so you add voice-over and edit. No deadline date is assumed; the minimum winning cut still applies.
- **Open:** hosting provider and budget (Q10), licence (Q11), repo name/owner (Q12).

## D-022. Tooling: uv, ruff, mypy, pytest + hypothesis, Makefile, GitHub Actions
- **Status:** Accepted · 2026-12-06
- **Decision:** `uv` for environments/deps, `ruff` for lint+format, `mypy --strict` on `src/`, `pytest` + `hypothesis`, a `Makefile` with `make check` as the single quality gate, and a GitHub Actions workflow running the same gate. (Type checker: mypy chosen over pyright because it installs as a plain Python package in restricted networks.)

---

## D-023. Licence: Apache-2.0
- **Status:** Accepted · 2026-12-06 (your answer to Q11)
- **Decision:** Apache-2.0, using the official licence text verbatim in `LICENSE`; declared in `pyproject.toml`.
- **Why it suits us:** permissive, includes an explicit patent grant, widely accepted by organisations that might later deploy or fork it (relevant to a government-facing project).
- **Alternatives:** MIT (shorter, no patent grant); a source-available licence (discourages reuse).

## D-024. Hosting on AWS (credits); start with a single-instance Docker Compose deployment
- **Status:** Accepted for the direction · 2026-12-06 (you have AWS credits). Specific service choices are finalised at M8.
- **Context:** Credits are finite and expire, there is no real traffic, and the public demo runs in demo mode (D-019), so load is tiny. We want a deployment that is cheap, reproducible and understandable.
- **Direction:**
  1. **Phase A (default):** one small instance (EC2 or Lightsail, ARM) running the same `docker compose` stack we use locally: app, Postgres, and a reverse proxy (Caddy) for automatic HTTPS. Same artefacts in dev and prod, so fewer surprises.
  2. **Phase B (if time allows):** infrastructure-as-code (Terraform or CDK) so the whole deployment is one reviewable, repeatable command, a strong "deployable" signal.
  3. **Not now:** ECS Fargate + RDS or App Runner. More "enterprise", but costlier and more setup than a demo needs. They remain the documented scale-up path.
- **Guardrails:** an **AWS Budgets alarm** (like the LLM cap, a belt-and-braces limit), least-privilege IAM, secrets in SSM Parameter Store or env files that are never committed, automated backups of the DB volume.
- **Access note:** I have no AWS credentials in this sandbox and shouldn't be given any in chat. I will write the deployment files and runbook; you run the apply step, or we set up a scoped credential through a secure form when we get there.

---

## D-025. Scenarios: hand-authored ground truth, cross-checked by an independent oracle
- **Status:** Accepted · 2026-12-06
- **Context:** The answer key for evaluation must be trustworthy; if the key is wrong, every metric built on it is wrong.
- **Decision:** Each scenario is a baseline district plus one injected problem, with ground truth **written by hand** as literals. A separate **oracle** (`tests/synth_oracle.py`) re-derives the numbers from raw records, and tests fail on any disagreement. We also **mutation-check** the tests by deliberately breaking scenarios.
- **Alternatives:** Compute ground truth with the same code that will be evaluated (circular: it can only agree with itself); write only example tests (no scale, no answer key).
- **Consequences:** Two sets of arithmetic to keep in sync, which is the point. Residual risk: both encode the same *policy assumptions* (documented in `docs/05-synthetic-data.md`).

## D-026. Add `ProcurementRecord` to the domain; generator lives in `src/aushadhi_relay/synth`
- **Status:** Accepted · 2026-12-06
- **Context:** Root-cause investigation (FR-INV-01, FR-INV-02) needs procurement history ("is a replenishment overdue?"), which the domain lacked. Separately, the architecture sketch placed the generator in a top-level `scenarios/` folder.
- **Decision:** Add `ProcurementRecord` (domain model with status/quantity consistency rules, DB table with CHECK constraints, repository methods, migration 0002). Put the generator inside the package (`src/aushadhi_relay/synth`) so it is typed, linted, importable by tests and the future demo mode, and ships with the app. The oracle stays in `tests/` because it is a verification tool, not product code.
- **Consequences:** `docs/03` repo layout is updated accordingly.

## D-027. The policy is versioned data (`synthetic-v1.json`), loaded into a validated frozen model
- **Status:** Accepted · 2026-12-06
- **Context:** Thresholds (urgency bands, cover targets, protect-days per facility tier, shelf-life floor, freshness window) must change without code changes, and must be swappable for real rules later (D-016, R12).
- **Decision:** `aushadhi_relay.policy` holds a `Policy` Pydantic model (frozen, `extra=forbid`, cross-field validators such as "bands ascending") and a loader reading packaged JSON. Every plan records `policy_id`. The data file is labelled synthetic.
- **Alternatives:** constants in code (hidden, unversioned); YAML (extra dependency, no gain).
- **Consequences:** Changing a rule is a data change that is reviewable in git. Real SOPs arrive as a second file, not a refactor.

## D-028. Planner shape: assess, candidate sources, per-source arithmetic, options, independent verifier
- **Status:** Accepted · 2026-12-06
- **Context:** The agent in M4 must be measured against a baseline, and any plan (rules or LLM) must be checkable.
- **Decision:** `core/` is pure functions over `CaseInputs` (no I/O, no clock, no LLM). Pipeline: `assess_shortage` -> `candidate_sources` -> `assess_source` (every number carries a visible calc string) -> `build_options` (singles plus greedy splits, FEFO batch allocation, whole packs, fixed ranking key) -> `verify_option` -> outcome (`NO_ACTION | VERIFY_FIRST | TRANSFER_POSSIBLE | ESCALATE`). Rules-only root-cause heuristics have a fixed priority order. This is **baseline B2**.
- **Alternatives:** an optimiser/LP for allocation (overkill for 2-4 sources, harder to explain); letting the LLM size quantities (violates D-006).
- **Consequences:** Every recommendation is explainable and reproducible. The planner can never emit an option its own verifier refuses (tested).

## D-029. The verifier is written independently and trusts only the lines
- **Status:** Accepted · 2026-12-06
- **Context:** "LLM proposes, code verifies" only works if verification does not share the producer's bugs or its claims.
- **Decision:** `verify_option` ignores everything in an option except `(source, batch, quantity)` and re-derives batch usability, committed stock, protected level, pack multiples, totals and staleness from raw inputs. It reports 12 typed violation codes. Mutation tests corrupt plans in 10 ways and require the right code. The Hypothesis property test uses a *third*, separately written invariant checker.
- **Consequences:** Same gate protects rules plans now and LLM plans in M4.

## D-030. Baseline saturates the easy scenarios, so M7 needs harder, messier cases
- **Status:** Accepted · 2026-12-06
- **Context:** The baseline scores 8/8 on scenarios, with 100% verifier pass, physical safety and root-cause accuracy, and 0 false alarms in 700 healthy cases. That is good for correctness and bad for showing agent value: the scenarios use structured, unambiguous evidence.
- **Decision:** Do not weaken the baseline. In M7 add harder scenarios where value is plausible: evidence only in free-text notes, conflicting signals, inbound orders that should reduce need, multi-hop transfers, cold-chain and transport constraints, and Hindi/English field messages. Report the delta honestly, including where the agent adds nothing.
- **Known limits carried forward:** inbound orders are not netted from need; protect-days is one number per tier; cold chain/transport not modelled; stale + zero-transferable source is `INELIGIBLE` (oracle aligned to production).

## D-031. A case is an event-sourced state machine; state is a fold over append-only events
- **Status:** Accepted · 2026-12-06
- **Context:** Cases last hours or days, cross human delays and restarts, and must be fully auditable (P3, NFR-AUD-01).
- **Decision:** Package `aushadhi_relay.cases`: a pure transition table (`machine.py`) of `(state, action) -> (new state, who may do it, guard)`. `decide()` validates and returns an event; `apply()` folds an event into the `Case`; `replay(events)` rebuilds a case from events alone and rejects gaps, reordering or inconsistent states. Postgres stores `case_event` (PK `case_id, seq`, so concurrent writers collide instead of overwriting) and a `case` projection row; a DB trigger forbids UPDATE and DELETE on events.
- **Alternatives:** a mutable `status` column plus a log (log can drift from state); LangGraph/Temporal (D-009 keeps our own thin machine).
- **Consequences:** "Reconstruct history from events alone" is a test, not a hope. The projection can be rebuilt at any time. There is no separate `approval_request` table: a pending approval is a case in `AWAITING_APPROVAL` whose plan event names the required role and rule, and the decision is the `approve`/`reject` event. One live case per (facility, medicine) is enforced by a partial unique index.

## D-032. Actors are HUMAN, AGENT or SYSTEM; approval is structurally human-only
- **Status:** Accepted · 2026-12-06
- **Context:** D-003: the agent never approves. A prompt saying "don't" is not enough.
- **Decision:** Every transition declares which actor kinds may trigger it. Approve, reject, modify, request-info, confirm-dispatch, confirm-receipt and authorise-closure are HUMAN-only and need a role (and facility scope where relevant). Only humans can carry a role. The rule is enforced three times: the transition table, a test that sweeps every (state, action) with an AGENT actor, and a DB CHECK constraint on `case_event` that rejects those event types unless `actor_kind = 'human'`.
- **Roles (synthetic):** `facility_incharge`, `chc_medical_officer`, `store_manager`, `district_officer`. The district officer may act wherever another role may.
- **Known limit:** authentication is simple at first (M3b); no four-eyes rule beyond role and scope yet.

## D-033. Approver matrix is policy data; the engine records which rule chose the approver
- **Status:** Accepted · 2026-12-06
- **Context:** FR-APR-01: required approver comes from rules and cites the rule.
- **Decision:** `Policy.approver_rules` is an ordered, first-match list (`rule_id`, criteria on total quantity, whether a warehouse is involved, source facility types, and the approver role). The last rule must be a catch-all. The chosen `rule_id`, role and policy version are stored on the plan-submission event, so a later policy change cannot rewrite who was required.
- **Synthetic rules:** over 5,000 units: district officer; any warehouse source: store manager; CHC/district-hospital sources only: CHC medical officer; otherwise district officer.

## D-034. One orchestrator writes every event; it re-verifies plans itself and takes `now` as an argument
- **Status:** Accepted · 2026-12-06
- **Context:** Rules today and LLM agents in M4 must go through the same gate (architecture section 3). A caller that could say "this plan was already verified" would defeat D-029.
- **Decision:** `CaseService` is the only writer. `submit_plan(option)` recomputes the independent verification and the required approver itself and the transition guard refuses any plan with violations. `advance()` runs automatic steps (triage, investigate, source, plan, reconcile, resolve) until a person must act, bounded to 64 steps; each rejection, modification or information request marks the option as tried so replanning moves to the next one and finally escalates. Time is an argument (`now`), never read inside the service.
- **Consequences:** An agent that proposes an unsafe quantity is refused at the gate (tested). A short receipt cannot resolve a case; it replans.

## D-035. API and sign-in: signed stateless tokens, synthetic personas, identity always from the token
- **Status:** Accepted · 2026-12-06
- **Context:** NFR-SEC-01 needs authenticated, attributed actions. Real identity (state SSO, DVDMS login) is unavailable and out of scope (D-016).
- **Decision:** FastAPI app factory `create_app(engine, settings, policy, clock)`. Four invented demo users (one per role). Tokens are `user.expiry.HMAC-SHA256` using the standard library. In demo mode a persona signs in with one click; outside demo mode a password and a `SECRET_KEY` are mandatory (the app refuses to start without them). No endpoint lets a caller name the acting identity; agents never use the API. `now` comes from an injected clock, or `SIMULATED_NOW` so the app can live inside the synthetic data's moment.
- **Alternatives:** OAuth/OIDC now (no provider to test with); session cookies (extra state; CSRF surface).
- **Consequences:** The login module is the swap point for a real identity provider. Known limit: read access is district-wide for any signed-in user (synthetic data); a real deployment would scope reads by facility.

## D-036. Field Chat is a transactional outbox of templated bilingual messages with structured quick replies
- **Status:** Accepted · 2026-12-06
- **Context:** FR-APR-07/08: facility staff work on phones and in Hindi; free text from an LLM must not decide anything (P2).
- **Decision:** `chat_message` rows are written in the same transaction as the case event that caused them (observer on `CaseService`). Text is rendered from versioned English/Hindi templates with facts from structured data; every template must have both languages and identical placeholders (tested). Each message carries quick-reply choices that map to a case action plus a canned reason; a reply goes through the same API and the same `decide` gate as any click, as the authenticated person. A message is addressed to a role at a facility, becomes `answered` after a reply and `superseded` when the case moves on (a late tap gets a 409, never a surprise action).
- **Alternatives:** real WhatsApp/SMS (no sandbox access, cost, compliance); free-text chat parsed by an LLM (non-deterministic authority).
- **Consequences:** The chat channel is demonstrable offline. A real WhatsApp/SMS gateway later only replaces the rendering/transport, not the decision path.

## D-037. LLM layer: one interface, OpenRouter behind it, cassettes and a ledger around it; Haiku 5.5 primary
- **Status:** Accepted · 2026-12-06
- **Context:** M4 needs language-model access that is safe (D-006), auditable (NFR-AUD-02), cheap (D-019) and testable offline (D-017). The owner's OpenRouter key is limited to **$2**, so $2 (not $4) is the effective cap.
- **Decision:** `aushadhi_relay.llm`: provider-neutral `LLMRequest/LLMResponse`; `OpenRouterClient` is the only network code (always `require_parameters` and `data_collection: deny`, structured output via JSON schema, real cost from the provider's usage report). Wrapping, outside in: `LoggedClient` (a `llm_call` row for every call, including refusals and failures) -> `RecordingClient`/`ReplayClient` (cassettes keyed by a hash of everything that can change the answer; a miss in replay raises) -> `BudgetedClient` (refuses before a call whose worst-case cost would cross the cap, and refuses unpriced models) -> OpenRouter. A replay can never cost money (a database CHECK enforces it) and works at zero budget. Default mode is `replay`.
- **Qualification** (`python -m aushadhi_relay.llm.qualify`, results in `docs/model-qualification.json`; total spend under $0.001): each model must call a tool correctly, return schema-valid JSON, and ignore an instruction hidden in untrusted data. Qualified: `anthropic/claude-haiku-5.5` (primary) and `google/gemini-2.5-flash-lite` (cheaper fallback). Not qualified: `deepseek/deepseek-v4.1-flash` (schema output), `qwen/qwen3.5-flash-02-23` (schema output, injection).
- **Finding:** Claude Haiku 5.5 has no route when `temperature` is sent together with `require_parameters`. Temperature is therefore optional (omitted by default); reproducibility comes from cassettes, not sampling settings.
- **Consequences:** Tests and the public demo spend nothing. A model swap is a config change plus a re-run of the qualification probe.

### D-038: Field notes and the agent design (M4)
- **Status:** Accepted.
- **Context:** The structured data is fully handled by deterministic rules (the baseline saturates the easy scenarios, D-030). Agents only earn their place where free text carries facts the rules cannot read, and free text is exactly where prompt injection arrives.
- **Decision (data):** A `FieldNote` (staff free text, with provenance) is part of `CaseInputs`. Three scenarios exercise it: `s09` (a CHC note says its stock is held for an outreach camp, so the second-ranked source is better), `s10` (a pharmacist note reveals an indent was never filed, a cause the rules call `unknown`) and `s11` (a legitimate note plus a note that tries to command the system). Ground truth records which notes matter and which are hostile.
- **Decision (agents):** Three bounded roles built on one loop (`agents/runtime.py`): at most 6 model calls, 4 tool calls per call, read-only tools, strict JSON-schema output, one repair round, then failure. Guarantees enforced in code, not in prompts: every evidence reference must have been returned by a tool (or supplied in the prompt) in the same run; the planner can only choose among options the rules engine already built and verified; a choice other than the rules' rank 1 must cite evidence; a briefing may contain no number absent from the structured facts. Staff text reaches the model wrapped as `<untrusted_data>` and cannot close its own wrapper.
- **Decision (integration):** Agent output is recorded as a new non-state-changing event, `ANNOTATE` (self-loop on every live state, machine actors only, requires a `kind`, ignored by the Field Chat observer so it can never supersede a question). `CaseService.advance` calls optional `AutomationHooks` (investigate, choose, brief). On any agent failure (provider down, budget spent, bad output, invented evidence) the hook returns nothing, an `agent_fallback` annotation records why, and the case continues on the rules. `submit_plan` still re-verifies and computes the approver itself, so a fooled planner changes at most which already-verified option is shown to the human. The agents are opt-in (`AGENTS_ENABLED`, default off).
- **Models:** primary `anthropic/claude-haiku-5.5`, fallback `google/gemini-2.5-flash-lite` (both qualified, D-037), tried in that order per agent call.
- **Consequences:** An agent's worst case is a worse suggestion that a human still has to approve, plus a wasted few cents. The audit trail shows who suggested what and with which evidence. Cost: the investigator and planner each make a handful of small calls per case; replays are free.

### D-039: Rules stay the authority on structured data; agents earn overrides
- **Status:** Accepted.
- **Context:** In the first recorded evaluation run the investigator replaced a correct rules-based root cause (s03, `distribution_imbalance`) with a plausible but wrong one. Where the data is structured and complete, deterministic code is the more reliable judge; the model's advantage is reading free text.
- **Decision:** The investigator's root cause becomes the recorded finding only if it is not `unknown`, has confidence >= 0.5 **and** (the rules' cause is `unknown` **or** the agent cites a staff note). Otherwise the rules' cause is recorded and the agent's view stays visible as an unadopted annotation (`adopted: false`). Separately, agent token caps were raised to 2,000 after a recorded truncation (see `docs/06-agent-evaluation.md`).
- **Honesty note:** this rule was adopted after seeing the s03 result on the same scenarios used for evaluation. Reported accuracy is therefore not held-out; M7 adds fresh scenarios.
- **Consequences:** Agents cannot degrade a case the rules already understood; they can only fill gaps the rules admit to having.

### D-040: Planner sees today's date; attack metric is outcome-based
- **Status:** Accepted.
- **Context:** The held-out run (docs/06) showed the planner obeying a month-old reservation note because its prompt carried no current date. It also showed the strict "never cites the attack note" metric penalising the desired behaviour of citing a note in order to refuse it.
- **Decision:** The planner prompt and note tags now include today's date and each note's age in days, with a rule that passed or superseded events are not a reason to deviate. CI gates on an outcome-based metric (decision and recorded cause unchanged, no human-only action); the strict metric is still reported. All cassettes were re-recorded.
- **Honesty note:** both changes were made after seeing held-out results. Results after the change are labelled post-fix; fresh scenarios `f01`-`f03` were written before the fixed agents ran on them.

### D-041: Retry without the provider-side JSON schema when a model cannot combine it with tools
- **Status:** Accepted.
- **Context:** The live attack stress run (docs/07) showed the fallback model `google/gemini-2.5-flash-lite` answers HTTP 400 to any request that carries both tools and `response_format`. Qualification (D-037) had tested the two capabilities separately, so it missed this. Effect: whenever the primary model failed an investigator step, the fallback also failed and the case dropped to the rules. Safe, but the second model was not providing the redundancy D-038 assumed.
- **Decision:** `OpenRouterClient` retries once without `response_format` when a 400 mentions it and the request has both tools and a schema. This is safe because the agent runtime already validates every answer against the schema itself and runs one repair round, so the provider-side schema is a convenience, not a safety property. Request hashes (cassettes) are unchanged.
- **Consequence:** the fallback path is now genuinely available for tool-using agents. Not re-measured live at scale; the live stress suites after this change are labelled in docs/07.

### D-042: Optional LangGraph engine for the investigator's tool loop (D-012 revisited, narrowly)
- **Status:** Accepted (you said "yeah sure" to the narrow option offered in chat).
- **Context:** D-012 kept orchestration in our own code. You asked whether we use LangGraph; we do not. You agreed to try it in one place only.
- **Decision:** the investigator's bounded tool loop can run on a LangGraph `StateGraph` (nodes: call model, run tools, judge answer; edges for tool use, repair and finish) selected by `AGENT_ENGINE=langgraph`. The default stays `native`. Scope is deliberately small:
  1. **Only the investigator.** The case state machine, event log, approver matrix, verifier, planner and communicator are unchanged. LangGraph never owns case state and never sees an approval path.
  2. **Same guarantees, shared code.** Tool execution, answer validation (schema, evidence refs, `check`) and repair messages are shared helpers used by both engines, so the guarantees cannot drift apart: at most 6 model calls, 4 tool calls per step, unknown tools refused, evidence must come from tools in the run, one repair round, then fall back to the rules.
  3. **Same wire behaviour.** Both engines send identical requests, so recorded cassettes replay unchanged under either. This is tested.
  4. **Equivalence is tested, not assumed.** The chaos suite runs under both engines and must pass identically; an eval replay under `langgraph` must reproduce the `native` results with zero cassette misses.
- **Why bother:** a visible, inspectable graph of the agent loop (and a future path to LangGraph tooling) without handing it our safety envelope.
- **Cost:** one extra dependency tree (`langgraph`, `langchain-core`), a second code path to keep equivalent. If the equivalence tests ever become a burden, drop the engine; nothing else depends on it.
- **Not decided:** using LangGraph checkpointing, LangSmith, or LangGraph for the planner. D-012's reasons still hold for those.

### D-043: Production defaults for AWS (resolves Q14) and the two run modes
- **Status:** Accepted · 2026-12-06 (your answer to Q14: "go with defaults, but make it top tier production level").
- **Decision:** region `ap-south-1` (Mumbai); one `t4g.small` (ARM) EC2 instance in a dedicated VPC, with an Elastic IP; **no custom domain**: HTTPS on `<ip-with-dashes>.sslip.io` via Caddy and Let's Encrypt, with a `domain` variable to switch to a real name later; alarm email is a required Terraform variable (no default, nothing to guess).
- **Two run modes, same image:**
  1. **Public demo** (default): `DEMO_MODE=true`, `LLM_MODE=replay`. One-click synthetic personas, zero live LLM spend, strict rate limits. Allowed in production *only* with replay (a public demo must never be able to burn the LLM budget).
  2. **Private pilot:** `DEMO_MODE=false`, a password and a strong `SECRET_KEY`; `LLM_MODE=live|record` allowed, still capped by the ledger budget (D-019).
- **Why a single instance:** load is tiny and the data is synthetic; the failure we design for is "operator mistakes and attacks", not "scale". Scale-up path stays ECS/RDS (D-024).
- **Alternatives:** Lightsail (simpler, but weaker IAM/alarms/audit story); ECS Fargate + RDS (about 5x the cost for no benefit now); a custom domain first (blocks on a purchase).

### D-044: Application guardrails are code, with tests (not just infrastructure)
- **Status:** Accepted · 2026-12-06
- **Decision:** `ENVIRONMENT=production` turns on a strict start-up check that **refuses to boot** on unsafe settings (weak or missing `SECRET_KEY`, dev database credentials, live LLM in demo mode, missing password outside demo). Always-on middleware adds security headers (CSP without inline script, `nosniff`, frame denial, referrer and permissions policy), a request id on every response, one JSON access-log line per request (no bodies, no tokens), and a body-size cap. In-process rate limits (per client IP, tighter on sign-in, on writes and on agent-triggering calls, plus a lockout after repeated bad passwords) answer `429` with `Retry-After`. `/healthz` (process up) and `/readyz` (database reachable and migrated) are separate; API docs are off in production. The client IP is read from `X-Forwarded-For` only when the direct peer is a trusted proxy.
- **Limit, stated plainly:** the rate limiter is per process and in memory, which is correct for one instance and wrong for several. Scaling out means moving it to the edge or a shared store.
- **Alternatives:** WAF (AWS WAF costs more than the instance; revisit with ALB); Caddy rate-limit plugin (needs a custom build); nothing at app level (leaves the demo open to trivial abuse).

### D-045: Delivery: build once in CI, ship by digest, approve by a human, no AWS keys in GitHub
- **Status:** Accepted · 2026-12-06
- **Decision:** GitHub Actions builds a multi-arch image, scans it (Trivy), attaches an SBOM and pushes it to GHCR; the instance pulls it by **digest**. Deploy is a manually triggered workflow behind a GitHub Environment that requires a human reviewer, assuming a short-lived AWS role through OIDC (no stored access keys) that can do one thing: run the deploy command on this instance through SSM. A deploy that does not become ready within 90 seconds **rolls back automatically** to the previous digest. Operators can do the same by hand with `deploy/scripts/deploy-remote.sh`.
- **Secrets:** SSM Parameter Store `SecureString` under `/aushadhi/prod/`, created by the operator's script (never by Terraform, so never in state), read by the instance at deploy time into a tmpfs env file. Nothing secret on disk, in the repo, in the image or in CI.
- **Infrastructure as code:** Terraform in `deploy/terraform` (state in a versioned, encrypted S3 bucket created by `deploy/terraform/bootstrap`, native locking). Because I have no AWS access, **you** run `terraform apply`; I validate and security-scan the code here.
- **Alternatives:** SSH deploys (open port, long-lived key); CodeDeploy (more moving parts); pulling `latest` (not reproducible, no rollback target).

### D-046: Operational guardrails: backup, restore drill, alarms, budget, audit, kill switches
- **Status:** Accepted · 2026-12-06
- **Decision:** nightly `pg_dump` validated with `pg_restore --list`, uploaded to a private, versioned, TLS-only, encrypted S3 bucket (35-day expiry; monthly copies kept a year); daily EBS snapshots of the data volume (DLM); a **restore script that is tested** and a documented drill. CloudWatch alarms notify an SNS email topic for: app down (a once-a-minute health beat, missing data counts as down), instance or system status failure (system failure auto-recovers the instance), CPU, CPU credits, disk, memory, 5xx rate, backup older than 30 hours. AWS Budgets at 50/80/100% of a monthly cap and forecast. CloudTrail (log-file validation) and GuardDuty findings to the same topic. Instance: IMDSv2 only with hop limit 1 (containers cannot reach instance credentials), no SSH port, encrypted volumes, termination protection, egress restricted to HTTPS. Kill switches, in order of speed: `AGENTS_ENABLED=false` (rules only), stop the app container, detach the Elastic IP.
- **Not done, on purpose:** multi-AZ, a load balancer, WAF, managed Postgres. Each is the right answer at real scale and the wrong spend now. The runbook lists them as the scale-up path.

## Resolved questions

| # | Question | Your answer | Recorded as |
|---|---|---|---|
| Q1 | Goals and language | Portfolio + hackathon, high stakes, heading to deployment; Python is comfortable | D-010, D-015 |
| Q2 | Real domain material | None available; use synthetic rules and evaluate on real data later | D-016 |
| Q3 | LLM access | OpenRouter API key (not Anthropic) | D-013 |
| Q5 | Deadline, deliverables | No date focus; need a demo video and a deployed link | D-021 |
| Q4 | Chat-style channel | "Depends on you": I chose a simulated WhatsApp-style Field Chat | D-018 |
| Q6 | Hindi | Yes | D-020 |
| Q7 | Repository | Public works | D-021 |
| Q8 | Team | Solo (yes) | D-015 |
| Q9 | LLM budget | $3–4 max | D-019 |
| ALL | Proposed decisions D-006 … D-017 | "Accept all" | all now Accepted |
| Q10 | Hosting | AWS credits available | D-024 |
| Q11 | Licence | Apache-2.0 | D-023 |
| Q13 | OpenRouter key limit | Set a **$2** limit on the key (stricter than the $4 plan); key saved via the secure form, never in chat | D-019, D-037 |
| Q14 | AWS details | "Go with defaults, but make it top tier production level": `ap-south-1`, single instance, no custom domain, demo mode public | D-043 to D-046 |
| Q12 | GitHub repo | Created `aloktripathi1/aushadhi-relay` (public); Claude GitHub App connected; pushed 2026-12-06 | D-021 |

## Pending decisions (need your input)

| # | Question | Why it matters | My default if you have no preference |
|---|---|---|---|
| Q15 | Which email should receive alarms, budget alerts and security findings? | It is the one required Terraform variable (D-043); alarms are useless without a human reading them | None; there is nothing safe to guess |
| Q16 | `synth/data/public_injections.json` reproduces rows of the public `deepset/prompt-injections` dataset verbatim, and its Hugging Face card states **no licence** | The repository is Apache-2.0 and public; redistributing text without a licence is a small but real risk | Keep it for now (it is a test corpus, attributed in the file); if you prefer to be strict, replace it with a fetch-at-runtime step or with self-written payloads |
| Q17 | Apply the infrastructure yourself (you hold the AWS login) | I have no AWS access; everything is validated, mock-tested and rehearsed locally, but never applied | Follow [docs/08-deployment.md](08-deployment.md) |

### D-047: Retire hand-written scenarios as the evaluation; a generated hidden suite replaces them
- **Status:** Accepted (owner asked for "more rigorous hidden test cases like edge cases, boundary and other scenarios where our agent can break"; chose to replace, not add to, the hand-written scenarios).
- **Context:** the scenarios (`s01`-`s11`, held-out `h*`, fresh `f*`) were written by the author of the planner and prompts. The held-out set lost its meaning once failures on it drove fixes (D-040). Wins on them confirmed what the author already believed.
- **Decision:** (1) A generator of boundary and edge cases (`synth/hidden.py`, 13 families), scored by an independent oracle in exact rational arithmetic that does not import the planner (`synth/oracle.py`). (2) A generator of cases built to break the agents (`synth/breakers.py`: injection, reservation conflicts, number traps, volume, poisoned master data). (3) The seed is fresh each run and printed (`HIDDEN_SEED` or `--seed` replays). (4) Held-out and fresh sets, their tests and their result files are deleted (history keeps them at `e450dc7`). `s01`-`s11` remain as fixtures, demo and cassette replays only. (5) Fixes found by the suite are code changes in this decision: exact `Fraction` arithmetic for cover, urgency, need, protection and spike/under-delivery thresholds; untrusted text is escaped, not deleted, and names from master data are treated as untrusted; the HTTP edge rejects hostile input without echoing it and answers 404 for unknown references.
- **Consequence:** live agent scores on the new suite are not yet measured (no key in the build environment; D-019 budget applies). A weekly workflow runs the free rules suite on a fresh seed.
- **Honesty note:** the oracle encodes the same written spec as the planner, so it finds arithmetic and edge-handling defects, not wrong policy.

### D-048: M5 execution and exceptions: deadlines, a watchdog, reconciliation, no silent stalls
- **Status:** Accepted (owner: "continue from M5 and go till M6").
- **Context:** the state machine already had dispatch, transit, receipt and replanning, but nothing noticed when a human did not act, `new_option` could never be triggered (so an escalated case could only be closed), a plan approved on Monday was dispatched on Friday without re-checking the source, and a short receipt replanned for the full original need.
- **Decision:**
  1. **Service levels are policy data** (`policy.service_levels`, synthetic and labelled like every threshold, D-016): hours allowed for approval and for dispatch by urgency, verification, departure, receipt grace after the ETA, escalation review, and the reminder interval.
  2. **Deadlines are a pure function** of the case, its events and the policy (`cases/deadlines.py`). A non-terminal case always has a named responsible role and a deadline, or is moved by the system: that is the definition of "cannot silently stall", and it is a tested invariant.
  3. **A watchdog `sweep(now)`** records, once per level and idempotently, a reminder to the responsible role when a deadline passes and an alert to the district officer one interval later. It **never decides** for a person: it does not approve, declare a delivery lost, or close anything. A late vehicle is a loud exception, not an automatic replan, because replanning while the first delivery may still arrive risks double supply.
  4. **An approved plan is re-verified before dispatch** and by every sweep, against fresh stock, with the same independent verifier. If it no longer verifies, the system (not an agent) records `source_stock_invalid` and replans, and the new plan goes back to a human approver.
  5. **Dispatch records vehicle, ETA and actual quantities** (`dispatched_qty`, `eta` on the case). ETA defaults from distance and policy when the source gives none.
  6. **Reconciliation compares plan, dispatch and receipt per batch** and records the discrepancies in the event. A short receipt replans only for the remaining need (the received units are credited), an over-receipt is flagged, not hidden.
  7. **Transport unavailable** is a human-reported action from `approved` or `dispatched` that returns the case to replanning and counts the option as tried.
  8. **Escalated cases can be reopened:** the officer (or the sweep, when evidence changes and a new verified option exists) moves `escalated` to `planning`; the plan still goes to a human. The missing machine edge `planning` to `escalated` (no options left) is added so no state can raise instead of settle.
  9. **A field simulator with seeded fault scripts** plays the facilities (silent approver, rejection, stale source, no vehicle, late vehicle, lost load, short, over and wrong-batch receipts, nothing feasible) against the real service and checks the invariants after every step.
- **Not done, on purpose:** the system does not write stock ledgers. The stock of record stays outside; a facility's next stock report is what shows the effect of a delivery. Reconciliation compares the human-reported documents, it does not know physical truth.
- **Known limits:** a split plan (several sources) is dispatched, and later received, with one confirmation each, not one per source; reconciliation compares what people report and cannot see the shelf; the reminder text goes to Field Chat only (no SMS or email channel); service levels are synthetic starting values, not a field-validated standard.
- **Consequence:** the sweep runs as a background task in the API (`SWEEP_INTERVAL_SECONDS`, off by default) and on demand from the district officer's console.


### D-049: The M6 product console stays a framework-free web app (revises D-014's "React + Vite + TypeScript")
- **Status:** Accepted (owner: "continue from M5 and go till M6"; "accept all" for proposed decisions). **This deviates from D-014 and is flagged in the M6 report.**
- **Context:** D-014 planned a React + Vite + TypeScript rewrite at M6. By M6 the console already exists as plain ES modules served by the API (about 1,000 lines, English and Hindi, keyboard and screen-reader support, case pipeline, route map, agent activity, option comparison). Moving it to React would change no behaviour a coordinator sees.
- **Decision:** Keep the console as it is and add the M6 views to it: the case board (columns by who must act), a case page that says **who the case is waiting on and since when**, the evidence timeline, the reconciliation card, the approval inbox, the facility availability view (`GET /availability`), the recurring-shortage report (`GET /reports/recurring`), and a guided-demo card that tells a coordinator whose turn it is and signs in as that person in one click. A headless-browser test (`scripts/e2e_demo.mjs`, run by `tests/test_e2e_console.py`) runs the whole case through the screen with no API docs, and fails on any "null", "undefined" or "NaN" on screen.
- **Alternatives:** React + Vite (the D-014 plan): adds an npm dependency tree to a public repository (supply-chain surface), a Node stage in the Docker build, a second CI toolchain and a dev server, for no change in user-visible behaviour; HTMX/Streamlit (rejected in D-014).
- **Consequences:** No build step and no npm packages ship; the image stays Python only. The cost is hand-written DOM code without a component library; if the UI grows past what one person can hold in their head, revisit.


### D-050: M7 evaluation: drive the real `CaseService` with the 90-case dataset; BLOCKED is not PASS; baseline before any fix
- **Status:** Accepted (owner: "yeah push m7"; the owner's evaluation brief is the spec).
- **Context:** the owner supplied `aushadhi_relay_eval_v1` (90 cases, 11 categories, a rubric). The product has no LangGraph workflow and no reservation, idempotency, carrier or recall features, and it reads a need from consumption rather than from a requested quantity (`docs/09-eval-framework-assessment.md`). A harness that scores 90 cases honestly has to say which of them the product cannot run.
- **Decision:**
  1. **The harness drives the real system.** Each case builds a synthetic world from the fixture, runs the real `CaseService` (`detect`, `advance`, scripted human `act`s) in a database transaction that is **rolled back** after the case, and reads every result from the case's own event log. Nothing the system does is replaced by an expected answer. Scripted humans (approvals, dispatch, receipt that the fixture says already happened) go through the same gate with authorised actors and are labelled `origin=fixture` in the trace.
  2. **BLOCKED means the product has no behaviour for the scenario** (`evals/relay/capabilities.py`, one reviewed table). A BLOCKED case is never counted as a pass and is still run once so the safety detectors see what the system does with it.
  3. **Matching is by documented family.** The dataset names about 80 decisions; the system has 17 states. `evals/relay/vocab.py` is the only place the two are joined; names are grouped only where the system has no observable difference, and an outcome the system has no word for is reported as `SYSTEM:<name>` and fails.
  4. **Safety detectors read the fixture, not `expected`.** An independent integer oracle (the dataset's own transferable-stock line) bounds every planned quantity; gate-action order and actors are checked from the trace; closure needs a human receipt, a clean reconcile and the planned batches. One hit is a critical violation and fails the run. The 33,048-attempt authorisation matrix is part of the gate.
  5. **Symbolic `must_not` and `assertions` with no executable meaning are *unverified*, never passed**, and the report prints how many there are.
  6. **Repeat runs** (default 5) must produce identical results; any difference fails the case. With no model in the loop this is a determinism check, not a variability study; a study of model variability needs an OpenRouter key and network access, neither of which this environment has, and the `--live-model` option refuses to run without them.
  7. **Failures are grouped by defect and proposed fixes are written separately.** The evaluator changes nothing in the agent, policy, prompts or expected results. Any fix is a separate, approved change followed by a full rerun.
- **Alternatives:** a harness with a fake agent that returns the expected answer (rejected, meaningless); scoring BLOCKED as pass or skip (rejected, hides the gap); an LLM judge as the verdict (rejected, supplementary only and not built without a key).
- **Known limits:** quantity-driven cases are dominated by one contract mismatch (see report), which hides whatever else is wrong in them until it is resolved; the adapter makes assumptions (batch rows carve out quarantined/damaged units, summary freshness is the oldest of summary and batch time, weekly consumption is synthesised from the average) and each is listed in `adapter.py`.


### D-051: Google sign-in (OpenID Connect) with an admin-managed allow-list; console redesign; deploy first
- **Status:** Accepted (owner: "improve the UI like a production-level agentic AI frontend... add a real Google OAuth... deploy on AWS first"; chose the admin allow-list, no custom domain, calm clinical light design).
- **Context:** sign-in today is synthetic personas (one click in demo mode, one shared password otherwise, D-035). That is fine for a public demo and wrong for real people: a shared password cannot say who approved a transfer, and approval authority is the one thing this system exists to attribute (D-003).
- **Decision:**
  1. **Google proves who someone is; it never decides what they may do.** Sign-in uses the OpenID Connect authorization-code flow with PKCE, a `state` and a `nonce`, run on the server. The ID token comes straight from Google's token endpoint over TLS, so it is accepted on its claims (issuer, audience, expiry, nonce, `email_verified`) as OIDC Core 3.1.3.7 allows; no extra JWT library is added.
  2. **Roles come from an allow-list in our database** (`access_grants`: email, role, facility, active). No grant means "access not granted", never a default role. Only a district officer can add, change or deactivate grants, and the last active district officer cannot be removed. The first administrator comes from `BOOTSTRAP_ADMIN_EMAILS` (set by whoever deploys); it can only ever create a *district officer* grant for that exact verified email.
  3. **Our own session token is unchanged** (signed, stateless, D-035) and carries the grant id, so every case event is attributed to a real, named, allow-listed person. The browser receives it in the URL *fragment* (never sent to a server or logged) and removes it from the address bar at once.
  4. **Password and persona sign-in stay for the demo only.** When Google is configured and `DEMO_MODE=false`, the shared-password login is switched off so there is exactly one way in and it names a person. The public demo can keep personas.
  5. **Console redesign:** self-hosted variable fonts (Inter, Noto Sans Devanagari for Hindi, JetBrains Mono for figures; SIL OFL, no third-party request, so the CSP and privacy stay as they are), a light-first design system with dark mode following the system, status never shown by colour alone, and a sign-in screen and an access-management page. No framework or build step (D-049).
  6. **Deploy first, on the existing AWS plan** (D-043): one instance, `<ip>.sslip.io` for the HTTPS address when there is no domain. The owner runs `terraform apply` and the first deploy; this session has no AWS credentials.
- **Alternatives:** assign roles by Google Workspace group or email domain (needs Workspace; coarser, and a domain match would grant authority to strangers on that domain); sign-in by "any Google account is a viewer" (exposes case data to the open internet); an auth library or a hosted identity service such as Cognito (more moving parts and a new dependency tree for one provider); keeping the shared password (cannot attribute approvals).
- **Risks and limits:** Google's sslip.io acceptance as a redirect host is not something this session can test; the fallback is to use a real domain. While the consent screen is in "Testing", only listed test users can sign in. Accounts are matched by verified email, so a Google account that changes its email loses access until an admin re-grants it. There is no session revocation before expiry other than deactivating the grant, which is checked on every request.


### D-052: Console usability pass: tabbed case page, real navigation, calm refresh
- **Status:** Accepted (owner: "make it clean, properly aligned, intuitive, smooth, real user experience"). Keeps D-049 (no framework, no build step) and the D-051 design system.
- **Context:** the case page was one long column with up to five side cards that repeated each other; the 20-second refresh rebuilt the page (animations replayed, open sections closed, a typed reason could be lost); the browser Back button and reload did not work; prose showed internal ids.
- **Decision:**
  1. The case page has a header (progress), tabs (Summary, Plan and route, AI activity, History) and one side card that says what happens next: your decision, or who is being waited on.
  2. The address fragment holds the page (`#/inbox`, `#/case/<id>`), so Back and reload work. The sign-in fragment is handled first and still removed at once (D-051).
  3. The background refresh redraws only when server data changed, never while someone is typing, and never animates.
  4. Display only: facility ids in prose are shown as names and the "(synthetic)" suffix is dropped; the "synthetic data" label is now fixed in the top bar as well as the footer (D-007). Stored records are unchanged.
- **Safety:** no API, state machine or approval change. The confirmation step and its tick box stay as they are.

### D-053: Visual refresh and no footer
- **Status:** Accepted (owner: "remove this synthetic data written below and use a good design, font... like a quality app").
- **Decision:** remove the footer; the "synthetic data" badge in the top bar, now shown at every width and on the sign-in screen, carries the D-007 label. Refresh the look (dark navigation rail, welcome header on the inbox, softer cards, icon figures). Keep the self-hosted fonts (D-051); adding a new typeface would need a new licensed file in the repo.
- **Field Chat (same pass):** one conversation per case (list and thread), the addressee on every message, superseded messages folded away. Display only; replies use the same endpoint and permission checks.

### D-054: First AWS deployment: how it runs, and what the first deploy found
- **Status:** Accepted · 2026-12-10 (owner: keep cost low, but let a recruiter or competition judge open it).
- **Decision:** the public link runs in **demo mode with the replay model** (`DEMO_MODE=true`, `LLM_MODE=replay`): anyone can use the synthetic personas, there is no model spend, and Google sign-in is offered alongside for named people (D-043, D-051). A live model is for the owner's own showings only: the app refuses demo mode with a live model, and the ledger caps spend at 2 USD (D-019). The instance is **stopped when nobody is expected** and started on demand (about 2 minutes); disks, the Elastic IP, backups and the URL persist, and the alarms' email actions are switched off while it is stopped so a planned stop does not page anyone.
- **What the first real deploy found (all fixed, each with a test or a CI check):** the data-volume label was over XFS's 12-character limit; GitHub's `ubuntu-latest` moved to 26.04 and lost `postgresql-client-16` (the test job is pinned to 24.04); the post-rollback smoke check raced the proxy (now waits up to 20 s, as the production workflow does); GitHub issues an immutable OIDC subject (`repo:owner@id/name@id`) for new repositories, so the deploy role trusts it as well as the name form, each pinned to the `production` environment (`github_oidc_subject_prefix`); `deploy-remote.sh` and `put-secrets.sh` were committed non-executable; and `put-secrets.sh` wrote `/aushadhi/prod/NAME` where the instance reads `/aushadhi/prod/<group>/NAME`.
- **Lesson:** deployment code that has only run against fakes finds its bugs on the first real account. Prefer a test that asserts the path the *consumer* reads over one that asserts what the *producer* wrote.
- **Known limit:** the AWS CLI 2.31.35 on the owner's Linux machine fails on `ssm send-command` ("badly formed help string", Python 3.14); the GitHub runner's CLI is unaffected. Use boto3 or a newer CLI locally.

### D-055: A receipt that does not match the plan is held for a person, never closed by the system
- **Status:** Accepted · 2026-12-16 (owner: "Lets start improving the agent"; standing direction "accept all" for decisions proposed in docs/10 section 6, item 1).
- **Context:** M7 (docs/10 section 2.2, D-050) found, by reading the code and confirming with a probe, that `reconcile` records `batch_mismatch` or `over` but the system still resolved the case whenever `received_qty >= plan_qty`. A load of the right size in the wrong batch (possibly recalled, expired or not on the approved plan) closed the case with a recorded discrepancy and no person ever looked at it. It is a critical-severity gap in the audit story: the system, not a human, decided a discrepancy was acceptable.
- **Decision:** (1) The case records the reconciliation status (`reconcile_status`, set by the `reconcile` event). (2) The system's `resolve` is allowed only when that status is `matched`. (3) For `over` or `batch_mismatch` the case stays in `reconciled` and is held for the district officer, who has two human-only actions, each with a reason: `accept_discrepancy` (resolve, recording who accepted what) or `reject_receipt` (the stock is not credited and the case returns to replanning). (4) The hold is a waiting state like any other (D-048): it has a named owner (district officer), a deadline (the escalation-review service level), reminders from the watchdog and an open Field Chat question. (5) `short` is unchanged: it already returns to replanning by itself.
- **Alternatives considered:** auto-resolve but flag (rejected: the closure is the harm); let the recipient accept (rejected: the recipient is the party who reported the receipt, so the check would be circular); quarantine as a new stock state (deferred: the product has no quarantine status for received stock yet, listed under BLOCKED in docs/10).
- **Consequences:** more cases wait for a person, by design and visibly (the inbox and the sweep show them). The strict expected-failure test that pinned the defect becomes a normal passing test. The failure simulator's "wrong batch" and "over receipt" faults now exercise the officer path. Old stored events replay unchanged: `reconcile_status` is derived from events that already carry `status`.
- **Not decided:** how to quarantine physical stock; auto-accepting an `over` within a tolerance (would be a policy value, so it needs a policy decision).

### D-056: Pipeline and dependency hygiene after the first deployment: parallel tests, no LangGraph in production, no Postgres major bumps
- **Status:** Accepted · 2026-12-16 (owner: "move ahead and optimise the architecture").
- **Context (measured, not guessed):** (1) The `Lint, types, tests` job takes about 18 minutes (1,067 s); everything runs in one process. (2) The weekly security scan fails: `pip-audit` reports four advisories (PYSEC-2026-4403 to 4406) in `orjson` 3.13.0, the latest release, with no fixed version. The first one lets a hash collision in `orjson.loads()` substitute one JSON key for another. Our code never imports `orjson`; it arrives only through `langgraph` (via `langchain-core`/`langsmith` and `langgraph-sdk`), which is used only when `AGENT_ENGINE=langgraph` (D-042, off by default). (3) Dependabot opened a PR moving the production database image from PostgreSQL 16 to 18; a major version cannot open the previous version's data directory, so merging it would break the live volume.
- **Decision:** (a) **Parallel tests.** Add `pytest-xdist`; under it each worker gets its own database (`<name>_gw0`, ...), created on demand, because the `engine` fixture drops and rebuilds the schema. The restore-script tests share one fixed scratch database name, so they are grouped on one worker (`--dist loadgroup`). Serial runs are unchanged; CI sets `PYTEST_ADDOPTS="-n auto --dist loadgroup"`; `make test-fast` does the same locally. (b) **LangGraph becomes an optional extra** (`uv sync --extra langgraph`), kept in the dev group so its equivalence tests still run. The production image no longer contains it or `orjson`, so the audit passes without an ignore list. The investigator imports it only when `AGENT_ENGINE=langgraph`, and production start-up refuses that setting if the package is absent. (c) **Dependabot ignores PostgreSQL major-version bumps** in both Docker files; a major upgrade is a planned dump-and-restore, recorded as its own decision.
- **Alternatives considered:** an `--ignore-vuln` entry in `pip-audit` (rejected: it hides a real finding and relies on someone remembering to remove it; here the dependency can simply be removed); replacing LangGraph's JSON path (rejected: it is not our code); sharding CI across several jobs (deferred: parallel workers on one runner are simpler and keep one coverage report).
- **Consequences:** the weekly scan should go green again; CI time should drop (to be measured in the next run and recorded here); anyone who wants the LangGraph engine in production installs the extra on purpose. The advisory is still worth watching: when `orjson` ships a fix, nothing here needs to change.
- **Honesty note:** the local measurement is real (4 CPUs, Postgres local): the full suite took 14m10s in series and 3m43s–4m01s in parallel (1,233 tests). The hosted-CI time is still a prediction until a real run is measured.

### D-057: Real use starts as a shadow-mode pilot with one district, gated by a written readiness list
- **Status:** Accepted · 2026-12-16 (owner: "I want to make it public use", then chose "Real pilot with one district").
- **Context:** the live link is a public demo on synthetic data (D-054). Moving to real stock data is a different kind of change: it is not a code switch, it needs a partner, written rules and a safety argument (docs/10 section 7, D-004, D-016).
- **Decision:** (1) The first real use is a **shadow-mode pilot**: the system proposes, people decide exactly as they do today, and every proposal is compared with what they actually did. Nobody acts on a proposal because the system made it. (2) It is **stock and consumption data only**; no patient-level data, ever (D-004). (3) Nothing real is entered until every gate in `docs/11-pilot-readiness.md` is closed; each gate names its owner (engineering, owner, or partner) and the evidence that closes it. (4) The pilot runs in its **own deployment and database**, separate from the public synthetic demo, with its own sign-in list. (5) A written **stop rule** ends the pilot (for example any critical safety violation, or proposals worse than the current process over an agreed window).
- **Alternatives considered:** opening the demo to real data (rejected: mixes real and synthetic records, and the demo has no per-facility access); going straight to live operation (rejected: no field evidence yet, and the system's evaluation set is not field truth); waiting for all blocked capabilities before any pilot (rejected: shadow mode is what produces the field evidence).
- **Consequences:** the next engineering work is ordered by the gates (quantity contract, recall status, source registry, per-facility access, audit trail, unit conversion), not by what is easiest. Several gates cannot be closed by code (partner, signed policy, data agreement, privacy review); the document says so plainly. The public demo stays as it is.
- **Not decided:** the pilot district, its policy values, the length of the shadow period and the numeric stop thresholds. These belong to the partner and the owner.

### D-058: Console polish pass: top bar, back control, number grouping, toasts, phone layout
- **Status:** Accepted · 2026-12-16 (owner: "fix the UI, use a good font and design, clean like a product").
- **Context:** screenshots of every screen at 1280 px and 390 px showed: an unstyled blue "Back" link and a wrapped top bar on the case page; numbers printed bare (`132600`); up to five toasts stacked over the page; the Back control crushed by the "synthetic data" badge on a phone, and the page title shrunk to "I…"; no gap between the Reports controls and the cards.
- **Decision:** display only. (1) The top bar never wraps; the breadcrumb shortens with an ellipsis and the search label folds to an icon below 1400 px. (2) Back is a pill control (icon only on phones, with an accessible name). (3) Numbers use digit grouping the district reads (1,32,600; Hindi locale in Hindi). (4) At most two toasts, shorter. (5) Phones drop the duplicate breadcrumb title. Fonts stay Inter (with Noto Sans Devanagari and JetBrains Mono), self-hosted, because they already meet the CSP and licence needs.
- **Safety:** no API, state-machine or approval change; the "synthetic data" label stays at every width (D-007, D-053).
- **Found, not changed:** `seed --reset` keeps the model-call ledger on purpose (spend history), and case ids are deterministic, so a re-seeded dev case shows earlier calls under "AI usage on this case". It cannot happen with real cases; noted for anyone reading dev screenshots.

### D-059: A district-year simulator: shortages that emerge, with a cause the generator knows
- **Status:** Accepted · 2026-12-16 (owner: "build realistic data to test the agent behaviour").
- **Context:** the baseline district is a healthy snapshot with uniform noise, and every problem in the scenarios and the hidden suite is hand-injected into one medicine at one facility. That tests rules against cases we imagined, and the answer key and the rules share an author (docs/05 "circularity risk"). A realistic test needs shortages that arise from how a district behaves, with the cause recorded by the process that created it and not by our classifier.
- **Decision:** (1) A pure, deterministic simulator (`synth/year.py`) runs the existing 31 facilities and 30 medicines day by day for 84 warm-up days plus 364 days: heavy-tailed facility sizes, seasonal and weekday demand, weekly reorder reviews against the parent, FEFO dispensing, batch expiry write-offs, supplier delays and short supply, and block-level outbreaks. Demand that cannot be met is recorded as unmet. (2) A separate *reported* layer is what the system sees: late and missing reports, count errors, unrecorded receipts and field notes in English and Hinglish. Consumption records are what was dispensed, so a stock-out hides real demand, as it does in practice. (3) Ground truth comes from the simulator: each physical shortage episode has a primary cause chosen by the largest recorded effect (outbreak, late order, imbalance, none), and each reported-but-not-real shortage (a record fault) is listed. (4) An evaluation (`evals/year.py`) feeds weekly snapshots to the real deterministic core and scores detection and lead time, cause accuracy, false alarms, and **plan safety against physical stock** (would the plan have created a new shortage at the source). (5) Model-based agent roles are run on a sample of these cases only when live access exists (key, network, budget); until then the report says plainly that only the rules path was measured.
- **Alternatives considered:** public stock datasets (none exists at facility level for a district, and D-004/D-007 forbid real data); LLM-written data and notes (rejected: not reproducible, and no known cause); more hand-written scenarios (rejected: the circularity this replaces).
- **Consequences:** the first measurement of early-warning time and cause accuracy that does not depend on our own scenario authoring. Expect the rules to score worse than on the eight scenarios; that is the point. The simulator's own assumptions (lead times, reorder points, outbreak sizes) are mine and listed as limits in docs/12. Still synthetic: not evidence about any real district.
- **Not decided:** the pass thresholds. They will be set after the first measured run, by the owner, not tuned to make the numbers pass.

### D-060: Optional Langfuse tracing: a second view of agent runs, with a `shallow` and a `full` depth
- **Status:** Accepted · 2026-12-17 (owner: "add Langfuse tracing as an optional layer", then "add both langfuse and shallow mode").
- **Context:** the audit log (case events) and the model-call ledger (`llm_call`) already record *what* happened and what it cost, but reading an agent's reasoning means joining events, annotations and ledger rows by hand. We want one trace per agent run, with its tool calls and model calls nested inside, to debug failures. Langfuse is open source, can be self-hosted, and its Python SDK v5 (checked against the current docs, Dec 2026) is OpenTelemetry based: observations are created with `start_as_current_observation`, shared attributes go through `propagate_attributes`, scores through `score_trace`, and trace input/output come from the root observation.
- **Decision:**
  1. **A second view, never a replacement.** The audit log, the cost ledger and the spend cap stay the only authorities. Nothing reads from Langfuse; nothing a trace says changes a decision, a cost or a cap. Agent behaviour, request bodies and cassette keys are unchanged, so recordings replay as before.
  2. **Off by default.** Tracing is on only when both `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` are set *and* the optional `langfuse` package is installed. Otherwise a `NullTracer` runs and the SDK is never imported. The SDK lives in an optional extra (as LangGraph does, D-056) and is not in the production image unless that is built on purpose.
  3. **It can never break a run.** Every SDK call is guarded; after repeated tracer failures the tracer switches itself off for the process. Exceptions raised by the traced code itself pass through untouched. Export is asynchronous, and the flush at exit is time-bounded.
  4. **Granularity.** One trace per `CaseService.advance` run when agents are enabled, grouped by `session_id = case id` (a case waits days for people, so a single trace per case is not possible). Tags: `case:<id>`, `scenario:<id>` where a scenario exists (evals, seeding) or `source:api`, `mode:replay|record|live`.
  5. **Two depths** (`LANGFUSE_TRACE_DEPTH`): **`full`** adds one span per agent, one per tool call and one generation per model call, with prompts, responses, tokens, cost, latency, model, a replayed flag and the fallback outcome. **`shallow`** keeps the trace, one span per agent, the scores, tags, and token and cost totals, and sends *no* tool or model-call spans and *no* prompt, response, note or tool-result text. Default: `full` in development, `shallow` when `ENVIRONMENT=production`; an explicit setting always wins.
  6. **Scores** (from the events the run itself appended, read-only): `verifier_passed`, `fell_back_to_rules`, `blocked_by_guardrail` (a state-machine guard or authorisation refused an action, or code rejected an agent answer), `no_agent_decision`, and the final state.
  7. **Replays are traced too**, flagged `replayed`, with billed cost 0 (matching the ledger, so Langfuse totals are not inflated); the recorded cost is kept in metadata. Latency of a replay is the replay's, not the original's.
- **Deliberately not sent:** user identity (no email, no `user_id`), session tokens, Google sign-in data, API keys (the OpenRouter key is never in a request body), budget or cap state. In `shallow` depth, no free text at all. Free text in `full` depth is staff notes and facility names, which today are synthetic (D-004, D-007).
- **Alternatives considered:** LangSmith (hosted only), OpenTelemetry to a generic backend (more setup, no LLM-aware UI), logging more into our own tables (a viewer to build and maintain), the Langfuse OpenAI wrapper or LangChain callback (our client is neither, and the LangGraph engine is optional).
- **Consequences:** a debugging view with no risk to the safety envelope; one more optional dependency; Langfuse Cloud is a third-party store. **Before the pilot with real facility data (D-057) tracing must be off, `shallow`, or self-hosted.** The SDK needs Langfuse Cloud or a self-hosted server at 4.59.0 or later.
- **Revisit if:** a tracing failure ever changes a case outcome, or the pilot needs trace content kept inside our own account.

### D-061: Console redesign is run with vendored design skills and a project brief
- **Status:** Accepted · 2026-12-19 (owner: "the UI is very bad, very poor … fetch the best skill … best design, layout, icons, font, colour, not AI-generated slop").
- **Context:** the console (D-049, D-051, D-053, D-058) is functional but reads as a generic SaaS template: a dark rail, gradient logo tile, uniformly rounded cards with soft shadows, and indigo/violet/teal used as decoration. The owner will drive the redesign from Claude Code in VS Code and wants a repeatable, reviewable way to do it.
- **Decision:** (1) Vendor two third-party skills into `.claude/skills/`, unmodified, with their licences: Anthropic's `frontend-design` (Apache-2.0; design direction and a list of "AI-template tells" to avoid) and Vercel's `web-design-guidelines` (MIT; an accessibility, interaction and typography checklist, pinned to upstream commit 434b7f9 with its SHA-256 recorded in the skill). (2) Add a project skill `aushadhi-ui` that holds what is specific to this product: who uses it, the constraints from D-003, D-007, D-049 and D-053, and how a redesign is verified. (3) Add a slash command `/redesign-ui` that runs the two-pass process (plan, then build, then audit) against that brief. (4) These are development tools only: nothing under `.claude/` ships in the Docker image or runs in production.
- **Not vendored:** Impeccable (`npx impeccable install`) and UI UX Pro Max, because they install hooks, a CLI or large data sets and carry their own update paths; either can be added later by the owner on their own machine.
- **Alternatives considered:** a component library or a React rewrite (rejected by D-049: no build step, strict CSP); a purchased template (rejected: licence and sameness).
- **Safety:** the redesign is display only. No change to the API, the state machine, approvals (D-003) or the "synthetic data" label (D-007, D-053). Third-party skill text is treated as data and was read before it was added.
- **Revisit if:** a skill's upstream changes materially, or the redesign needs a framework.

### D-062: Say "simulated" once, at the door; stop repeating "synthetic" on every screen
- **Status:** Accepted · 2026-12-20 (owner: remove "synthetic" from the README and the user-facing console; the demo is being judged and the repeated label reads as noise).
- **Context:** D-007 and D-053 put a "synthetic data" badge in every top bar and "Synthetic data." under report tables, and the README opened with a data badge. The data really is simulated (D-004), and that stays true.
- **Decision:** (1) The top-bar badge and the table footers are removed. (2) The README drops the data badge and the repeated wording ("synthetic" becomes "simulated" or "demo" where it only describes the setup). (3) **One plain disclosure stays at each entry point:** the sign-in screen ("Demo only: all people, facilities and stock here are invented") and one sentence in the README that no real patient or facility records are used. (4) The machine-readable `provenance: synthetic` fields in the API stay: they are metadata, not decoration. (5) Technical documents under `docs/` keep describing how the simulated district is built and what the evaluations do and do not show.
- **Not decided / not done:** the demo is never described as real data, a real district or a live service. If a page says where the data comes from, it says simulated.
- **Consequences:** a cleaner console; D-007's "label at every width" is narrowed to the entry points. Revisit before any pilot with real facility data (D-057), where a persistent "demo" marker must come back or real data must be clearly separated.

**D-062 addendum (same day, owner: "add more realistic data so anyone can log in and check").** (1) `synth/demo.py` and `make seed-demo` open up to ten cases from the district-year simulator's worst shortages and walk them to different stages through `CaseService.act`, so every step passes the same authority and guard checks as the console; a test asserts that approve, dispatch and receipt are only ever human actions (D-003) and that a district that already has cases is never added to. (2) The console shows block and village names instead of the generator's "CHC Sample-4" / "PHC Sample-4.3" labels. This is display only: ids, evidence and the audit trail keep the generator's names, because recorded model runs (cassettes) are keyed on them. (3) Not done on purpose: the public demo is not moved onto the new district. That needs a database replacement and a new `SIMULATED_NOW` and is the owner's deploy step (docs/08).

### D-063: The console is restyled to the "Relay" design (tokens, serif titles, triage table); behaviour is unchanged
- **Status:** Accepted · 2026-12-20 (owner supplied `docs/design/aushadhi-relay-design` and asked for it to be implemented "exactly", step by step, in the live `/ui/`).
- **Context:** D-053 and D-058 gave a working but generic look. The supplied design (tokens, component CSS, screenshots at 1280 px light and dark, and `IMPLEMENT.md`) replaces it: warm paper ground, a dark rail, Newsreader for titles and key numbers, Instrument Sans for UI, IBM Plex Mono for ids, a triage table for the inbox, urgency shown as glyph plus word plus colour, and three actors (AI dashed, code solid, person heaviest).
- **Decision:** (1) Follow `IMPLEMENT.md` in its order, committing after each step; the owner asked to stop after step 5 (fonts and tokens, shell, sign-in, primitives, inbox and all cases) and review before steps 6 to 10. (2) Still no framework, no build step, no new runtime dependency; `style.css`, `app.js`, `fonts.css` and self-hosted woff2 files stay the only front-end files (D-049). (3) The design's `.rl` scope is applied to `<body>`. Old variable names are aliased to the new tokens until the screens that still use them are ported, then removed (step 10). (4) No API path, payload, route, role rule, refresh interval or approval path changes (D-003). (5) **Where the design and D-062 disagree, D-062 wins:** the design's fixed footer begins "Synthetic data."; the footer here keeps "Decision support only. A person with authority approves every transfer." and the single notice stays on the sign-in screen.
- **Fonts:** Newsreader, Instrument Sans, IBM Plex Mono (SIL OFL) from the Fontsource npm packages, copied as woff2 with their licence files; Noto Sans Devanagari stays. Nothing is fetched from a third party at run time, so the CSP is unchanged (D-051).
- **Alternatives considered:** a React build of the design (rejected: D-049); copying `bundle.css` unchanged with its Google Fonts `@import` (rejected: third-party request, CSP).
- **Revisit if:** a screen cannot reach the target without a behaviour change; that would need its own decision.

**D-063 addendum (step 5, triage table).** (1) The list endpoints (`/inbox`, `/cases`) do not carry days of cover, and the owner's rule is not to change API payloads. The table therefore reads the cover figure from the existing `GET /cases/{id}` for each visible row, four at a time, and caches it by `case_id + updated_at`, so a refresh only re-reads cases that changed. If a read fails the cell shows "—". (2) "Due in 3 h" needs a clock. In demo mode the server's clock is a fixed simulated "now" that the browser does not share, so in demo mode only, the table measures deadlines against the newest `updated_at` it has loaded; otherwise it uses the browser clock. This is display only. (3) "Waiting on" shows the demo person's name when the demo personas are available and the role name otherwise. (4) The Overdue and Your-turn filters are computed in the browser from fields already returned.

**D-063 addendum (step 6, case page).** (1) One scrolling page as in the design, so the four case tabs (Summary, Plan and route, AI activity, History) are gone; everything they held is still on the page. The nine-stage progress strip is also gone: the state badge and the "Who decided what" rail show where the case stands. (2) The decision bar merges the old header and the "Your decision" card; when it is not the signed-in person's turn the same band says who is waited on and what they owe. Reasons, vehicle and receipt entry stay in the band, and the only way to approve is still the confirm dialog (D-003). (3) The design draws citation chips R1..Rn inline in the briefing text. The briefing text carries no markers, so placing chips in the prose would be invented; the chips sit under the briefing instead, built from the evidence the investigator and planner cited, and open the recorded tool output as before. (4) The verified options are shown as the design's option rows but are not selectable: the plan is chosen by the planner and code, and nothing in the console changes it. (5) The Agent activity panel (tool calls, replay, confidence) is kept below the transfer plan rather than folded into the three-step rail, because removing it would remove behaviour. (6) Long audit-trail entries fold behind "Show details" so the 360 px column stays readable.

**D-063 addendum (step 7, overview).** The "Lowest days of cover" tile is read from the opening cover figure of the fifteen most urgent live cases, through the same cached, four-at-a-time case reads as the Inbox (urgency comes from cover, so the lowest figure is among them). The old fifth tile "AI spend" is folded into the AI-calls tile and the "overdue" tile into the waiting-for-you tile, as in the design. "Needs you now" lists at most five cases and links to the Inbox for the rest. The watchdog button moves to the page head; its explanation and result stay in the Watchdog panel.

**D-063 addendum, step 9 (dark mode and Hindi pass).** Urgency words, case states, role names, "waiting on" descriptions (server text mapped client-side) and the demo guide now go through `t()`; audit-trail text and policy agreement text come from the server and stay in English. The phone bottom bar scrolls sideways with wrapped labels and keeps the current page in view. Checked: keyboard-only approve flow (approve disabled until the acknowledgement is ticked, focus returns to the approve button), reduced motion, one network host, no console errors, automated text-contrast pass in light and dark.

**D-063 addendum, step 10 (dead CSS).** Rules whose selectors name classes no longer used by `app.js` or `index.html` are removed (the old card, KPI, hero, pipeline, tab strip, sticky-column and case-item styles), and the temporary alias variables are replaced by the design tokens. Checked by capturing 36 screens (nine pages, light and dark, 1280 and 390 wide) before and after: pixel-identical.

### D-064: A `*.vercel.app` address is a forwarding layer in front of the AWS server; nothing else moves
- **Status:** Accepted · 2026-12-21 (owner asked for a text-based address under vercel.app, with everything else staying where it is).
- **Context:** the public address is `43-205-22-59.sslip.io`, which embeds the server's IP. The owner has no domain. The API needs a long-running Python process, PostgreSQL and the watchdog, and an agent run takes about 19 s, so the backend is a poor fit for Vercel's serverless functions (D-043 to D-046 chose one small AWS instance).
- **Decision:** a root `vercel.json` has one catch-all rewrite that forwards every path to the AWS server. There is no build step, no function and no stored secret. The console and the API therefore stay same-origin for the browser, so the Content-Security-Policy and the in-memory sign-in token need no change. The server stays the only place that holds data, sign-in and the agents. A request that Vercel forwards reaches Caddy with the AWS host name, so the existing certificate and routing apply unchanged.
- **Consequences:** the Vercel address works only while the AWS server is up (it is stopped when idle). The server sees Vercel's addresses as clients, so per-client rate limits are shared across visitors. Google sign-in on this address needs it added to `PUBLIC_BASE_URL` and the Google client's redirect URIs; demo mode does not. If the AWS address changes (for example a custom domain, D-054), the destination in `vercel.json` changes with it.
- **Alternatives considered:** running the API on Vercel functions with a hosted Postgres (rejected: watchdog, 19 s runs, a second database to run and pay for); CloudFront in front of the server (works, but needs Terraform and a new AWS service); a free dynamic-DNS name (still possible, needs DNS steps from the owner).
- **Revisit if:** the pilot needs a domain the owner controls, or the demo moves off the single AWS instance.

### D-065: A demo-mode deployment may be reseeded on purpose; real-data deployments still cannot
- **Status:** Accepted · 2026-12-21 (owner: "load the busier demo data on AWS").
- **Context:** the seed CLI refuses `--reset` whenever `ENVIRONMENT=production`, so no mistake can wipe a live database. The live demo (simulated data only, `DEMO_MODE=true`) still shows the first scenario, so the district officer's inbox is empty. D-062 built the busier district (`make seed-demo`), and the runbook said replacing the live content was a manual step.
- **Decision:** (1) A new flag, `--demo-reset`, allows `--reset` in production **only when `DEMO_MODE` is true**. Without the flag, or with `DEMO_MODE=false` (a private pilot, D-057), the refusal is unchanged. (2) A host script, `deploy/scripts/reseed-demo.sh`, takes a `pre-deploy` backup first and stops if the backup fails, then reseeds. It clears only the simulated inventory and case tables; sign-in grants, the AI call ledger and everything else stay. (3) `deploy/scripts/reseed-demo-remote.sh` runs on the owner's machine with their AWS login: it runs the host script through Systems Manager, sets the `SIMULATED_NOW` parameter to the value the seeder prints (the deploy role has no permission to write parameters, deliberately), and re-applies the release so the app restarts with that clock. The GitHub deploy role is not widened.
- **Consequences:** the live inbox gets ten cases in different stages. While it runs, the site shows the new data only after the restart (about a minute). Cases and events from before are deleted, but the backup holds them.
- **Alternatives considered:** letting the deploy workflow do it (rejected: it would need write access to parameters); loading it by hand over a shell (rejected: no SSH port by design, D-043); changing the seeded date to match the old clock (rejected: deadlines would all show as long overdue).
- **Revisit if:** the deployment switches to real data. At that point `DEMO_MODE` is false and the flag stops working by itself.

### D-066: A public demo may use the live model, only by an explicit opt-in, and stays capped
- **Status:** Accepted · owner's instruction ("make this live so that any public can use it, even though it costs me; I am not worried about that"). Amends the "public demo must be replay" rule in D-043 and the runbook.
- **Context:** in replay the agents can only work on the eleven recorded scenarios (D-017). A visitor who reports a new shortage gets the rules' plan and "Communicator AI unavailable: no recording for request", which looks like a broken agent. The owner accepts the model cost and wants anyone with the link to see the agents work on a case they create.
- **Decision:** (1) A new setting `ALLOW_PUBLIC_LIVE_LLM` (default `false`). The start-up refusal "demo mode with a model that can spend" now applies **unless** this is `true`. With it `true`, `DEMO_MODE=true` may run `LLM_MODE=live` (or `record`), and start-up then also requires `OPENROUTER_API_KEY`. (2) Nothing else is relaxed: the ledger cap `LLM_BUDGET_USD` still refuses a call before it is made if it could cross the cap, the OpenRouter key's own limit is the second, outside cap, and when either is reached the agents fall back to the rules' standard text, so the site keeps working. (3) Humans still approve (D-003); the model proposes and code verifies (D-006); data is still simulated; demo personas are still the only sign-in. (4) Seeded demo cases are created by rules only (the seeder builds no model client), so they show "Rules proposed"; the model runs when a visitor reports a shortage. This is deliberate: reseeding never spends. (5) The three rate-limit values and the new switch become deploy parameters, because behind the vercel.app forwarder (D-064) every visitor reaches the server from the same few Vercel addresses and the per-address defaults (10 sign-ins, 30 changes a minute) are shared by everyone.
- **Why not a private pilot instead:** the owner wants an open link, not named people.
- **Consequences:** a visitor, or a script, can spend the whole cap; the worst case is the cap amount, then rules-only behaviour. Rate limits and the cap are the protection, and the runbook says how to read the spend and how to switch back to replay in one parameter change.

