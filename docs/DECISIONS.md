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
| D-006 | Deterministic core, LLM at the edges | Proposed |
| D-007 | Synthetic data behind adapter interfaces | Proposed |
| D-008 | Case = explicit, durable state machine with append-only events | Proposed |
| D-009 | Build a rules-based baseline before the agent | Proposed |
| D-010 | Python + FastAPI + Pydantic | Accepted |
| D-011 | PostgreSQL (+ SQLAlchemy/Alembic) | Proposed |
| D-012 | Own thin orchestration, not an agent framework (for now) | Proposed |
| D-013 | All LLM access via an `LLMClient` interface, backed by OpenRouter; model per role configurable | Accepted |
| D-014 | Thin console from M3, polished React UI at M6 | Proposed |
| D-015 | Product ambition: competition-grade and deployment-bound | Accepted |
| D-016 | Synthetic, clearly-labelled policy rules; validate on real data later | Accepted |
| D-017 | Record/replay LLM cassettes and a model-qualification test | Proposed |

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
- **Status:** Proposed · 2026-12-06
- **Context:** Quantities, expiry checks and approver selection must be exactly right and testable.
- **Decision:** All arithmetic, eligibility and policy decisions are deterministic, pure functions. The LLM reads unstructured material, hypothesises causes, compares options in language, and drafts text. Its output is schema-validated and re-verified by code.
- **Alternatives:** (a) LLM does everything via tool calls and free text (simpler to build, impossible to trust or test); (b) no LLM at all (safe, but cannot investigate messy evidence or explain well).
- **Consequences:** Two kinds of code to maintain; much higher confidence.
- **Revisit if:** the baseline matches the agent on every metric, which would mean the LLM is not adding value.

## D-007. Synthetic data behind adapter interfaces
- **Status:** Proposed · 2026-12-06
- **Context:** We have no verified access to DVDMS/e-Aushadhi; the brief forbids claiming integration without it.
- **Decision:** Build a scenario generator with injected defects and ground truth; hide it behind data-adapter interfaces so a real adapter can replace it later.
- **Alternatives:** Hand-written fixtures (too small, no ground-truth eval); scrape public data (unlikely to exist at needed granularity).
- **Consequences:** Honest limits on real-world claims; generator doubles as test bed and eval set.

## D-008. Case = explicit, durable state machine with append-only events
- **Status:** Proposed · 2026-12-06
- **Decision:** States and transitions as in architecture §4. Every transition appends an immutable event. Current state is derivable from events.
- **Alternatives:** Let an LLM agent hold state in its conversation memory (loses state on restart, unauditable); event-sourcing framework (heavy).
- **Consequences:** Upfront design effort; restartable, auditable cases.

## D-009. Build a rules-based baseline before the agent
- **Status:** Proposed · 2026-12-06
- **Context:** The brief says success must be measured against rule-based baselines.
- **Decision:** M2 builds a no-LLM planner (baseline B2). The agent must beat it on defined metrics.
- **Consequences:** The "agent" arrives later (M4), but we will know whether it is worth having.

## D-010. Python + FastAPI + Pydantic
- **Status:** Accepted · 2026-12-06 (you confirmed Python is comfortable)
- **Decision:** Python 3.13 with FastAPI. Pydantic models are shared between API validation and LLM structured output.
- **Alternatives:** TypeScript/Node (single-language stack), Django.

## D-011. PostgreSQL (+ SQLAlchemy 2 / Alembic)
- **Status:** Proposed · 2026-12-06
- **Decision:** Postgres 16 from day one, via Docker Compose. JSONB for event payloads/evidence; `pgvector` later for retrieval.
- **Alternatives:** SQLite for speed of start (no concurrency, no pgvector), MongoDB (weaker integrity guarantees for an audit-heavy domain).

## D-012. Own thin orchestration, not an agent framework (for now)
- **Status:** Proposed · 2026-12-06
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
- **Status:** Proposed · 2026-12-06 (revised after you said this is a competition and deployment-bound project)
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
- **Status:** Proposed · 2026-12-06
- **Context:** LLM calls are slow, cost money, and are non-deterministic; evaluations must be reproducible; and model/provider capability varies on OpenRouter.
- **Decision:**
  1. **Cassettes:** in tests and evals, LLM responses are recorded once and replayed, so CI is free, fast and deterministic. Live runs are an explicit opt-in.
  2. **Model qualification:** before a model is allowed for a role, it must pass a small fixed test: valid tool calls, schema-valid outputs, refuses injected instructions in documents, doesn't invent numbers. Results are saved in `evals/`.
- **Alternatives:** Hit the live API in tests (flaky, costly); only mock (never learns real model behaviour).

---

## Resolved questions

| # | Question | Your answer | Recorded as |
|---|---|---|---|
| Q1 | Goals and language | Portfolio + hackathon, high stakes, heading to deployment; Python is comfortable | D-010, D-015 |
| Q2 | Real domain material | None available; use synthetic rules and evaluate on real data later | D-016 |
| Q3 | LLM access | OpenRouter API key (not Anthropic) | D-013 |

## Pending decisions (need your input)

| # | Question | Why it matters | My default if you have no preference |
|---|---|---|---|
| Q5 | **Deadline and hackathon details**: submission date, judging criteria, required deliverables (demo video, deck, repo, hosted link?), team size | Sets how much of M4–M8 fits; judging criteria decide what we polish | Plan for a full path, with a pre-agreed "minimum winning cut" |
| Q4 | **Interface priority**: web console, or also a chat/WhatsApp-style channel for field staff? | A chat surface is a strong differentiator for low-connectivity users | Web console first; a simulated chat channel as a stretch goal |
| Q6 | **Language**: English only, or Hindi messages early? | Hindi drafts are cheap with an LLM and visibly relevant to UP | English core; Hindi drafting for requests/notifications as a stretch |
| Q7 | **Repository hosting**: push to a private GitHub repo? | Needed for CI and for backup; my sandbox disappears when idle | Local git now; push once you say so |
| Q8 | **Team**: are you solo? | Affects scope and parallelism | Solo |
| Q9 | **Budget** for LLM calls (rough monthly cap) | Drives model choice and cassette discipline | Low budget; cheap models for most roles |
