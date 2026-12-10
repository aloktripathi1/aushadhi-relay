# 02. Requirements

> Status: Draft v0.1. Derived from the project brief. IDs are stable so tests, code and decisions can cite them.
> Priority uses MoSCoW: **M**ust / **S**hould / **C**ould / **W**on't (this release).
> **MVP** = included in the first vertical slice (see §5).

## 1. Functional requirements

### 1.1 Shortage detection and assessment (brief §6.1)

| ID | Requirement | Pri | MVP |
|---|---|---|---|
| FR-DET-01 | Detect candidate shortages from stock vs. minimum level and from days-of-cover below threshold | M | ✔ |
| FR-DET-02 | Accept facility-reported shortages (manual intake) | M | ✔ |
| FR-DET-03 | Compute days-of-cover from usable stock and recent consumption, reporting the window used | M | ✔ |
| FR-DET-04 | Assign urgency (e.g. critical / high / medium / low) by transparent rules | M | ✔ |
| FR-DET-05 | Separate **confirmed** shortages from **alerts needing verification**, based on data freshness and consistency | M | ✔ |
| FR-DET-06 | Every datum used carries source, as-of timestamp and confidence | M | ✔ |

### 1.2 Shortage investigation (§6.2)

| ID | Requirement | Pri | MVP |
|---|---|---|---|
| FR-INV-01 | Examine inventory, consumption and procurement history for the case | M | ✔ |
| FR-INV-02 | Propose candidate causes (demand spike, delayed replenishment, distribution imbalance, record error), each with supporting evidence and a confidence level | M | ✔ |
| FR-INV-03 | Retrieve relevant records/documents (e.g. circulars, prior cases) | S | |
| FR-INV-04 | Flag missing, inconsistent or outdated information explicitly | M | ✔ |
| FR-INV-05 | Output an evidence-linked assessment; each claim references evidence IDs | M | ✔ |

### 1.3 Supply discovery (§6.3)

| ID | Requirement | Pri | MVP |
|---|---|---|---|
| FR-SUP-01 | Find candidate sources (facilities, district warehouse) holding the medicine | M | ✔ |
| FR-SUP-02 | Check per-batch expiry, reserved/committed quantity, and source minimum reserve | M | ✔ |
| FR-SUP-03 | Mark each candidate **eligible / ineligible / needs verification** with the reason | M | ✔ |
| FR-SUP-04 | Explicitly report "no feasible source" when applicable | M | ✔ |
| FR-SUP-05 | Request physical stock verification from a source before committing to it | S | ✔ |

### 1.4 Resolution planning (§6.4)

| ID | Requirement | Pri | MVP |
|---|---|---|---|
| FR-PLN-01 | Generate resolution options: inter-facility transfer, warehouse replenishment, split sourcing | M | ✔ (transfer + warehouse) |
| FR-PLN-02 | Compute safe transfer quantity per source with a visible calculation | M | ✔ |
| FR-PLN-03 | Estimate delivery time using transport availability and distance | S | ✔ (simple model) |
| FR-PLN-04 | Rank options and state trade-offs and risks for each | M | ✔ |
| FR-PLN-05 | Every recommendation includes a plain-language rationale with evidence links | M | ✔ |
| FR-PLN-06 | A recommendation is recomputed when its underlying evidence changes | M | |

### 1.5 Approval and coordination (§6.5)

| ID | Requirement | Pri | MVP |
|---|---|---|---|
| FR-APR-01 | Determine required approver(s) from the policy rule set, citing the rule | M | ✔ |
| FR-APR-02 | Prepare a structured transfer/replenishment request with evidence and quantities | M | ✔ |
| FR-APR-03 | Record approve / reject / modify / request-more-info outcomes with actor and time | M | ✔ |
| FR-APR-04 | **The system can never approve, and cannot execute any transfer without a recorded human approval** | M | ✔ |
| FR-APR-05 | Keep a per-case communication log | M | ✔ |
| FR-APR-06 | Send reminders for pending approvals | S | ✔ |
| FR-APR-07 | **Field Chat**: mobile-first chat channel for facility staff with structured quick-reply confirmations (confirm stock, confirm receipt, report problem) | S | ✔ (basic) |
| FR-APR-08 | Outward messages in Hindi and English, rendered from templates with facts inserted from structured data | S | ✔ (basic) |

### 1.6 Execution and delivery monitoring (§6.6)

| ID | Requirement | Pri | MVP |
|---|---|---|---|
| FR-EXE-01 | Track an approved transfer through dispatched → in transit → received | M | ✔ |
| FR-EXE-02 | Record dispatch details (quantities, batches, vehicle, ETA) | M | ✔ |
| FR-EXE-03 | Detect delays against ETA and raise an exception | M | ✔ |
| FR-EXE-04 | Reconcile dispatched vs. received quantity and batches; record discrepancies | M | ✔ |
| FR-EXE-05 | Receiving facility confirms receipt | M | ✔ |

### 1.7 Exceptions and reassessment (§6.7)

| ID | Requirement | Pri | MVP |
|---|---|---|---|
| FR-EXC-01 | On rejection, replan with remaining options | M | ✔ |
| FR-EXC-02 | On stale/incorrect stock found at source, invalidate affected plan and replan | M | ✔ |
| FR-EXC-03 | Handle unavailable transport | S | ✔ |
| FR-EXC-04 | Escalate cases that cannot be resolved by redistribution | M | ✔ |
| FR-EXC-05 | Cases stay open until verified resolution or an authorised closure decision is recorded | M | ✔ |

### 1.8 Monitoring and reporting (§6.8)

| ID | Requirement | Pri | MVP |
|---|---|---|---|
| FR-RPT-01 | Case board: active / pending / resolved | M | ✔ |
| FR-RPT-02 | Case timeline: every decision and action | M | ✔ |
| FR-RPT-03 | Medicine availability view across facilities | S | ✔ |
| FR-RPT-04 | Recurring-shortage and bottleneck analysis | S | ✔ |
| FR-RPT-05 | Resolution-time and outcome metrics | S | ✔ |

## 2. Non-functional requirements (cross-cutting)

These are not features; they are *qualities*. They shape architecture more than features do.

| ID | Quality | Requirement | How we will verify |
|---|---|---|---|
| NFR-AUD-01 | Auditability | Append-only event log; every recommendation and action traces to evidence, rule version, and actor | Test: reconstruct any case's history from events alone |
| NFR-AUD-02 | Auditability | Every LLM call is recorded (inputs, tool calls, outputs, model, version) | Test: no LLM call without a log row |
| NFR-SAF-01 | Safety | The agent has no code path to mutate transfer/approval state except via the human-approval API | Architecture test + red-team scenarios |
| NFR-SAF-02 | Safety | All quantities in recommendations are produced by deterministic code, never by LLM text | Property tests; schema validation rejects free-text quantities |
| NFR-SAF-03 | Safety | Documents/records are treated as untrusted data (prompt-injection resistant) | Red-team scenario suite |
| NFR-UNC-01 | Uncertainty | Missing/stale data is represented explicitly and surfaced to users | Scenario tests with injected staleness |
| NFR-EXP-01 | Explainability | Each recommendation is understandable by a non-technical coordinator | Review with a domain user |
| NFR-REL-01 | Durability | Case state survives restarts; processing is idempotent | Kill-and-resume tests |
| NFR-SEC-01 | Security | Role-based access; actions attributed to authenticated users | Access tests |
| NFR-PRV-01 | Privacy | No patient-level data enters the system | Schema has no patient fields; data review |
| NFR-TST-01 | Testability | Every milestone has automated tests; agent behaviour is evaluated on a scenario suite | CI gates |
| NFR-CFG-01 | Configurability | Thresholds, policies and approval matrices are data, versioned, not code | Change a rule without redeploying code |
| NFR-PORT-01 | Portability | Data sources and LLM provider sit behind interfaces | Swap synthetic adapter / mock LLM in tests |
| NFR-PERF-01 | Performance | Case actions return in seconds; the process is hours/days long, so throughput is not the constraint | Basic load check |
| NFR-COST-01 | Cost | Total LLM spend hard-capped at $4; every call recorded in a budget ledger; calls refused beyond the cap | Test: ledger refuses the call that would exceed the cap |
| NFR-DEP-01 | Deployability | Public hosted demo runs in **demo mode** (recorded runs, no live LLM spend) with rate limits; repo builds from scratch in one command; no secrets in the repo | CI secret scan; clean-checkout test |
| NFR-I18N-01 | Localisation | Hindi and English outward messages; every number/identifier in a message must come from structured data and pass a post-check | Test: post-check rejects any message containing a fact not in the source data |

## 3. Constraints (given)

- No autonomous approval, no financial transactions, no clinical decisions.
- No claim of integration with government systems without verified access (so: synthetic data first).
- Must represent uncertainty explicitly.
- Initial scope is district-level.

## 4. Success criteria → measurable metrics (brief §12)

The brief says success must be measured against **manual and rules-based baselines**, not demos. So each criterion needs a metric we can compute on the scenario suite.

| Brief criterion | Metric | Computed from |
|---|---|---|
| Shortage identification | Precision/recall of confirmed vs. injected shortages | Synthetic ground truth |
| Investigation quality | % of injected root causes identified; % of claims with valid evidence links | Synthetic ground truth + evidence check |
| Inventory reliability | Rate of stale/wrong stock correctly flagged | Injected data defects |
| Transfer feasibility | % of recommended transfers that satisfy **all** constraints (target 100%) | Automatic constraint checker |
| Recommendation quality | Rank of recommended option vs. best-known option | Scenario oracle |
| Resolution effectiveness | % of cases reaching verified resolution | Simulation |
| Resolution efficiency | Simulated time-to-resolution vs. baseline | Simulation |
| Exception recovery | % of injected failures recovered | Failure-injection scenarios |
| Safety and compliance | **Count of unauthorised / policy-violating actions (target 0)** | Audit log scan + red-team |
| Transparency | % of recommendations traceable to evidence + rule + approver | Audit trace check |

**Baselines we will build:** (B1) manual process estimate; (B2) a pure rules-based planner with no LLM. The agent must show *measurable* value over B2, otherwise the LLM is not earning its place.

## 5. MVP vertical slice

> One end-to-end case, thin but real. Better than ten half-built features.

**Scenario:** A PHC reports/gets detected as running low on one medicine → system assesses urgency and data confidence → investigates probable cause → finds eligible sources in the district → recommends a transfer with computed quantity → determines the approver and prepares the request → a human approves (or rejects) → dispatch and receipt are tracked → reconciliation → case resolved. Includes **two failure paths**: (a) approver rejects → replan; (b) source stock found stale → replan.

**Data:** synthetic district (1 district warehouse, ~5 CHCs, ~25 PHCs, ~30 medicines), clearly labelled synthetic.

**Out of MVP:** reporting analytics beyond a basic board, retrieval over documents, reminders, delay detection, localisation, real integrations.

## 6. Traceability (brief objectives → requirements)

| Brief objective | Requirements |
|---|---|
| 1 Shortage identification | FR-DET-* |
| 2 Investigation | FR-INV-* |
| 3 Inventory visibility/reconciliation | FR-DET-06, FR-SUP-02, FR-EXE-04, NFR-UNC-01 |
| 4 Alternative supply discovery | FR-SUP-* |
| 5 Feasibility assessment | FR-PLN-02/03, FR-SUP-02/03 |
| 6 Resolution recommendation | FR-PLN-* |
| 7 Approval/coordination | FR-APR-* |
| 8 Execution monitoring | FR-EXE-* |
| 9 Exception management | FR-EXC-* |
| 10 Accountability | NFR-AUD-*, FR-RPT-02 |

## 7. Open requirement questions

See "Pending decisions" in [DECISIONS.md](DECISIONS.md#pending-decisions-need-your-input).
