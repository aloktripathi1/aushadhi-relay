# 03. Architecture and Tech Stack (Proposal)

> Status: **Proposed.** Nothing here is final until marked Accepted in [DECISIONS.md](DECISIONS.md). Alternatives are listed so you can overrule me.

## 1. Architectural principles

| # | Principle | Why |
|---|---|---|
| P1 | **Deterministic core, agentic shell.** Maths, eligibility and policy checks are plain code. LLMs read, reason, compare, explain, draft. | LLMs are unreliable at exact arithmetic and rules; a wrong quantity here means a real shortage. Also makes testing tractable. |
| P2 | **LLM proposes, code verifies, human approves.** | Matches the brief's human-authorisation constraint and gives three independent safety layers. |
| P3 | **A case is a durable state machine.** Explicit states, explicit transitions, persisted. | Cases last hours/days and cross human delays, restarts and failures. |
| P4 | **Evidence-first.** Claims reference evidence records; no evidence, no claim. | Auditability and explainability requirements. |
| P5 | **Uncertainty is data.** Every fact has `source`, `as_of`, `confidence`. | The brief forbids treating assumptions as facts. |
| P6 | **Append-only event log is the source of truth for history.** | Reconstructable audit trail. |
| P7 | **Adapters at the edges.** Data sources, LLM, notifier are interfaces. | We have no real data access (A1); LLM hosting may be constrained (A4). |
| P8 | **Policy and thresholds are versioned data, not code.** | Rules differ by state/district and change. |
| P9 | **The agent is structurally limited.** Tools are the only way it acts, and tools cannot do forbidden things. | Safer than prompt-only instructions. |

## 2. System context

```mermaid
flowchart LR
  subgraph Users
    PH[Facility pharmacist]
    DC[District coordinator]
    AP[Approving authority]
    WH[Warehouse / transport]
  end
  subgraph Relay[Aushadhi Relay]
    UI[Web UI / API]
    CORE[Case engine + Agents]
    DB[(Postgres)]
  end
  subgraph Sources[Data sources, behind adapters]
    SYN[Synthetic data - MVP]
    DV[DVDMS export - future, if access verified]
  end
  LLM[LLM provider - behind interface]
  NOTIF[Notifier: in-app now, SMS/WhatsApp/email later]

  PH & DC & AP & WH --> UI --> CORE
  CORE <--> DB
  CORE --> LLM
  CORE --> NOTIF
  Sources --> CORE
```

## 3. Logical components

```mermaid
flowchart TB
  subgraph Edge[Edge / interfaces]
    API[REST API - FastAPI]
    UIc[Web UI]
    NTF[Notifier adapter]
    DAD[Data adapters: inventory, consumption, procurement, logistics]
  end
  subgraph Agentic[Agentic layer - non-deterministic]
    ORC[Case orchestrator]
    INVA[Investigator]
    PLNA[Planner]
    COMA[Communicator]
  end
  subgraph Det[Deterministic core - testable, no LLM]
    COV[Coverage + urgency]
    ELG[Source eligibility]
    QTY[Transfer quantity calculator]
    RNK[Option ranker]
    POL[Policy engine: approver, limits]
    VER[Plan verifier]
  end
  subgraph Store[Persistence]
    DB[(Relational store)]
    EVT[(Append-only case events)]
    EVD[(Evidence store)]
    LLMLOG[(LLM call log)]
  end

  API --> ORC
  UIc --> API
  DAD --> DB
  ORC --> INVA & PLNA & COMA
  INVA & PLNA --> Det
  ORC --> POL
  PLNA --> VER
  ORC --> EVT
  INVA --> EVD
  Agentic --> LLMLOG
  ORC --> NTF
  Det --> DB
```

**Key idea:** agents never write case state directly. They call **tools** that read data, run deterministic calculations, or *propose* things. The **orchestrator** validates proposals (via the Verifier and Policy engine) and is the only component that writes transitions, and only through the same code paths that human actions use.

## 4. Case lifecycle (state machine)

```mermaid
stateDiagram-v2
  [*] --> DETECTED
  DETECTED --> NEEDS_VERIFICATION: data stale / inconsistent
  NEEDS_VERIFICATION --> TRIAGED: facility confirms
  NEEDS_VERIFICATION --> CLOSED_NOT_A_SHORTAGE: refuted
  DETECTED --> TRIAGED: confirmed
  TRIAGED --> INVESTIGATING
  INVESTIGATING --> SOURCING
  SOURCING --> PLANNING: candidates found
  SOURCING --> ESCALATED: no feasible source
  PLANNING --> AWAITING_APPROVAL: plan verified
  AWAITING_APPROVAL --> APPROVED: human approves
  AWAITING_APPROVAL --> REPLANNING: rejected / modified / info requested
  REPLANNING --> PLANNING
  REPLANNING --> ESCALATED: options exhausted
  APPROVED --> DISPATCHED
  APPROVED --> REPLANNING: source stock invalid
  DISPATCHED --> IN_TRANSIT
  IN_TRANSIT --> RECEIVED
  IN_TRANSIT --> REPLANNING: failed / lost / badly delayed
  RECEIVED --> RECONCILED
  RECONCILED --> RESOLVED: shortage verifiably closed
  RECONCILED --> REPLANNING: quantity short
  ESCALATED --> CLOSED_UNRESOLVED: authorised closure recorded
  ESCALATED --> PLANNING: new option appears
  RESOLVED --> [*]
  CLOSED_UNRESOLVED --> [*]
  CLOSED_NOT_A_SHORTAGE --> [*]
```

Rules enforced by the engine (not by the LLM):

- Only a **human actor with approver role** can cause `AWAITING_APPROVAL → APPROVED`.
- `PLANNING → AWAITING_APPROVAL` requires the **Plan verifier** to pass (all constraints satisfied, evidence linked).
- Any transition writes an immutable event with actor, reason, evidence refs, and rule version.
- `RESOLVED` requires a receipt confirmation, not merely "approved" or "dispatched". This implements the brief's "a submitted request is not a resolution".

## 5. Agents: bounded roles, not one free-roaming agent

| Role | Job | Tools it may call | May it change state? |
|---|---|---|---|
| **Investigator** | Explain why the shortage happened; flag data defects | read inventory/consumption/procurement, run coverage calc, search records, record evidence | Only writes evidence and a structured assessment |
| **Planner** | Compare options and explain trade-offs | find sources, run eligibility, run quantity calculator, estimate transit, rank | Only *proposes* plans; verifier must pass |
| **Communicator** | Draft approval requests and messages | read case, render templates | Drafts only; sending goes through orchestrator |
| **Orchestrator** | Advance the case state machine | everything above + persistence | Yes, via validated transitions only |

Each LLM role is a **bounded tool-use loop**: a step limit, a fixed tool set, and structured (schema-validated) output. We start with the simplest pattern that works (a workflow with LLM steps) and only add autonomy where it measurably helps.

**Permission matrix (initial):**

| Action | Agent alone | Needs human |
|---|---|---|
| Read data, compute, record evidence | ✔ | |
| Mark alert vs. confirmed shortage | ✔ (rules) | Facility confirms if data is stale |
| Draft and submit an **approval request** | ✔ | |
| Notify requester/coordinator of status | ✔ | |
| Approve / modify a transfer | ✘ | Approver |
| Authorise dispatch of stock | ✘ | Warehouse / source facility |
| Confirm receipt | ✘ | Receiving facility |
| Close a case as unresolved | ✘ | Authorised official |

## 6. Core calculations (draft, to be validated with domain experts)

All implemented as pure, unit-tested functions. Shown here so the maths is reviewable.

```
usable_stock(f, m, t)   = Σ batches b of (m at f)
                            with expiry(b) > t + horizon, not quarantined, not reserved
avg_daily_use(f, m)     = consumption over last W days / W        (W configurable; window recorded)
days_of_cover(f, m)     = usable_stock / avg_daily_use            (∞ if no use; flagged)
urgency                 = f(days_of_cover, lead_time_to_replenish, criticality_of_medicine)

source_surplus(s, m)    = usable_stock(s, m)
                          − reserved(s, m)
                          − committed_outgoing(s, m)
                          − min_reserve_policy(s, m)
                          − expected_use(s, m, until next replenishment)
transferable(s, m)      = max(0, source_surplus) rounded down to pack size, capped by policy limit
need(r, m)              = target_cover_days × avg_daily_use(r, m) − usable_stock(r, m) − inbound(r, m)
shelf_life_ok(b)        = expiry(b) − (t + transit_days) ≥ min_remaining_shelf_life(policy)
                          and covers need within the receiver's consumption pace
```

**Invariants to property-test:** a plan never drives any source below its protected level; quantities are non-negative and in pack multiples; no expired or too-near-expiry batch is allocated; total allocated ≤ need (unless policy allows buffer).

**Data freshness:** each stock reading has `as_of`. If `now − as_of` exceeds a per-facility threshold, confidence drops and the plan includes a *verification step* before commitment (FR-SUP-05).

## 7. Core data model (conceptual)

```
Facility(id, type[PHC|CHC|DH|WAREHOUSE], parent_id, district, lat, lon, ...)
Medicine(id, name, form, strength, pack_size, criticality, in_EDL_for[tiers])
StockSnapshot(facility_id, medicine_id, batch_no, qty, expiry, status, as_of, source, confidence)
ConsumptionRecord(facility_id, medicine_id, period, qty, source)
ProcurementRecord(order_id, medicine_id, to_node, qty_ordered, qty_received, ordered_at, expected_at, status)
Commitment(node_id, medicine_id, qty, reason, until)
TransportResource(id, base_facility, capacity, availability)
PolicyRule(id, version, type, params, citation, effective_from)       -- approver matrix, limits, thresholds
Case(id, facility_id, medicine_id, state, urgency, opened_at, ...)
CaseEvent(id, case_id, seq, type, actor, payload, evidence_refs, rule_version, at)   -- append-only
Evidence(id, case_id, kind, source_ref, content_hash, summary, as_of)
Recommendation(id, case_id, options[], chosen_rank, rationale, evidence_refs, verifier_result)
ApprovalRequest(id, case_id, approver_role, status, decision, decided_by, decided_at, comment)
Transfer(id, case_id, from, to, lines[batch, qty], status)
Shipment(id, transfer_id, dispatched_at, eta, vehicle, status)
Receipt(id, shipment_id, received_at, lines[batch, qty], discrepancies)
LLMCall(id, case_id, role, model, prompt_hash, tool_calls, output, tokens, at)
```

## 8. Synthetic data and the evaluation harness

Because of A1, we build a **scenario generator**: it creates a district world and injects *known* situations with ground truth (demand spike, delayed shipment, stale stock at a source, near-expiry batch, reserved stock, no feasible source, transport unavailable, rejection). The same generator is the **test bed** (unit and integration tests), the **eval set** (metrics in requirements §4) and the **demo data**.

## 9. Tech stack: recommendation and alternatives

| Concern | Recommended | Why | Main alternatives |
|---|---|---|---|
| Language | **Python 3.13** | Best AI/data ecosystem, strong typing available, fast to iterate | TypeScript (one language end to end, weaker data tooling) |
| API framework | **FastAPI + Pydantic v2** | Typed schemas double as validation for LLM structured outputs; auto OpenAPI | Django (batteries, heavier), Flask |
| Database | **PostgreSQL 16** | Transactions, JSONB for events/evidence, constraints, later `pgvector` for retrieval; installed here | SQLite (simplest start, no concurrency or pgvector), MongoDB (weaker integrity) |
| ORM + migrations | **SQLAlchemy 2 + Alembic** | Mature, explicit, migration history | SQLModel, raw SQL + psycopg |
| LLM access | **OpenRouter** (OpenAI-compatible chat completions + tools + JSON-schema outputs) behind our own `LLMClient` interface; model per role configurable; `require_parameters` and `data_collection: deny` on by default | You hold an OpenRouter key; one gateway to many models; interface keeps it swappable (A4); see D-013 | Direct vendor SDKs, LiteLLM, self-hosted open models |
| Agent orchestration | **Own explicit state machine + bounded tool-use loops**, persisted in Postgres | Maximum transparency/auditability; fewer abstractions to learn; fits P3 | LangGraph (good graph/checkpoint features, adds abstraction), Temporal (excellent durability, heavy ops), Celery |
| Background work and timers | **Postgres-backed job table + small worker** (e.g. APScheduler or a polling loop) | No extra infra for MVP | Redis + RQ/Celery, Temporal |
| Retrieval (later) | **pgvector** + keyword search | Same DB | Dedicated vector DB (overkill) |
| Frontend | **React + TypeScript + Vite**, introduced at M6; before that Swagger UI and CLI | Case board, timelines, approval inbox need real UI | Streamlit/HTMX (faster, less capable for role-based flows) |
| Testing | **pytest**, **hypothesis** (property tests), scenario eval harness, LLM record/replay cassettes (D-017) | Invariants matter more than examples; evals must be reproducible | |
| Tooling | **uv**, **ruff**, **pyright/mypy**, **pre-commit**, GitHub Actions CI | Fast, standard | poetry, black+flake8 |
| Local infra | **Docker Compose** (Postgres) | Reproducible | Native Postgres |
| Observability | **structlog** + `LLMCall` table first; OpenTelemetry / Langfuse later | Audit needs first, dashboards later | |

### Suggested repo layout (created at M1, not yet)

```
aushadhi-relay/
  docs/                      # this documentation
  src/aushadhi_relay/
    domain/                  # entities, enums, value objects (no I/O)
    core/                    # deterministic logic: coverage, eligibility, quantity, ranking, verifier
    policy/                  # policy engine + rule loader
    cases/                   # state machine, transitions, event log
    agents/                  # investigator, planner, communicator, tool definitions, LLMClient
    adapters/                # data sources (synthetic, future DVDMS), notifier
    api/                     # FastAPI routers, auth, schemas
    worker/                  # jobs, timers
  # (the synthetic world generator and scenarios live in src/aushadhi_relay/synth, see D-026)
  evals/                     # metrics, baseline planner (B2), eval runner
  tests/
  web/                       # React UI (M6)
  data/policy/               # versioned policy files (synthetic, labelled)
```

## 10. Security, privacy, compliance notes

- **No patient data** anywhere in the schema (NFR-PRV-01). Only facility-level supply data.
- **Role-based access** with attributed actions; approvals are tied to authenticated identities.
- **Prompt-injection hygiene:** retrieved text is wrapped as untrusted data; tools never take instructions from data; the verifier re-checks everything the LLM proposes.
- **Data residency / sending supply data to an external LLM** may be restricted for government deployments (A4). Mitigations: swappable `LLMClient`; OpenRouter `data_collection: deny` and optional `zdr`; log exactly what is sent; keep prompts minimal; no patient data exists to leak. A self-hosted model remains a supported path.
- **Secrets** via environment variables, never committed (`.env` is git-ignored).

## 11. Trade-offs we are knowingly making

| Choice | Cost | Why accepted |
|---|---|---|
| Custom state machine instead of an agent framework | More code to write | Transparency, auditability, and you learn how it works. We can adopt a framework later behind the same interfaces |
| Synthetic data only | Real-world messiness is under-represented | Only honest option now; mitigate with defect injection |
| Rule-based baseline built first | Slower to a "wow" demo | Required by the brief's own success criteria |
| Postgres from day one | Slightly more setup than SQLite | Avoids migration pain; constraints help enforce the audit rules |
