# Evaluation framework: implementation assessment (before any harness code)

> Written from the source, not from the documentation. Everything below was checked in `src/` at commit `be56265`. The dataset is `aushadhi_relay_eval_v1` (90 synthetic cases, `SYNTHETIC-EVAL-POLICY-v1`). **No harness has been built yet and no case has been run.** The statuses in the last table are a *pre-run estimate* made from each case's fixture; the harness will compute BLOCKED from declared capabilities, and the real run supersedes this page.

## 1. What the system actually is (verified)

| Question | Finding (source) |
|---|---|
| LangGraph entry point | **There is no LangGraph workflow.** LangGraph is used only as an optional engine for the *investigator's tool loop* (`agents/graph.py`, `AGENT_ENGINE=langgraph`; default is the native loop). The case workflow is a hand-written state machine: `cases/machine.py` (transition table) driven by `cases/service.py` (`CaseService`). |
| Agent nodes | Three LLM roles, each optional and each wrapped so any failure falls back to the rules (`agents/driver.py`): **investigator** (read-only tool loop, proposes a root cause), **planner** (chooses *among already-verified options*, never invents one), **communicator** (drafts the EN/HI briefing). Everything else (assessment, eligibility, quantities, options, verification, routing, deadlines, reconciliation) is deterministic code in `core/` and `cases/`. |
| Tools | Five **read-only, in-process** functions the investigator may call (`agents/tools.py`): `get_assessment`, `get_stock`, `get_consumption`, `get_orders`, `get_notes`. They read a prebuilt `CaseInputs` object. There is no `reserve_stock`, no dispatch tool, no inventory API and no external call to fail. |
| Entry points | `POST /cases/detect` takes only `recipient_id` and `medicine_id`; `POST /cases/{id}/actions` takes an action name plus payload; actor identity comes from the signed token. In process: `CaseService.start(...)` and `.act(case_id, action, actor, now, ...)`. |
| Persistence | PostgreSQL via SQLAlchemy and Alembic. `shortage_case` is a projection; `case_event` is the append-only source of truth (`db/case_store.py`). Concurrent writers of one case collide on the `(case_id, seq)` primary key (optimistic concurrency). **No workflow checkpointing exists** (no `checkpoint` anywhere in `src/`). |
| Approval | A human-only gate in the state machine and in DB CHECK constraints; the approver role comes from the policy's approver table (AP-1..), not a single role. |
| Inventory reservation | **Does not exist.** The system never writes a stock ledger or a reservation (D-048). `Commitment` rows are read as input only; nothing in `src/` creates one. Two live cases can therefore plan against the same physical stock. |
| Dispatch and delivery | `confirm_dispatch`, `mark_in_transit` and `confirm_receipt` are **human actions** that move the case; no agent or tool dispatches. Delivery reconciliation compares *reported* batches (`cases/reconcile.py`). |
| Test infrastructure | pytest with a real PostgreSQL (real migrations), 1,112 tests, a seeded fault simulator (`synth/field.py`), a hidden boundary suite with an independent oracle (`synth/hidden.py`, `synth/oracle.py`), cassette replay for LLM calls. No LLM key is configured in this environment, so agent runs are replay-only. |
| Clock | Injected everywhere (`now` argument); there is no wall-clock call in core logic, so the fixture clock can be honoured. |

## 2. Dataset fields against the real inputs and outputs

| Dataset | System | Gap |
|---|---|---|
| `input.clock` | `now` passed to `CaseService` | none |
| `input.request.requested_quantity`, `request_id`, `needed_by`, `required_valid_until`, `operational_priority` | **no equivalent.** The system *computes* the need (`target_cover_days x daily use - usable stock`) and takes no requested quantity, deadline, validity horizon, priority or request id | contract mismatch; affects every case whose expected quantity is "the requested 100" |
| `destination.inventory`, `sources[].inventory` (`on_hand`, `reserved`, `quarantined`, `damaged`, `minimum_source_reserve`, per-batch rows) | `StockBatch` rows (batch, qty, expiry, status AVAILABLE/QUARANTINED, provenance) plus node-level `Commitment` | no `damaged` or `recalled` status; no per-batch reserved; reserve is `protect_days` of the source's own use, not an absolute `minimum_source_reserve` |
| `input.policy` | `Policy` (`policy/synthetic-v1.json`) | freshness is in whole days (dataset: 24 hours); urgency thresholds are in days of cover (compatible); approver is a table keyed by route (dataset: one role) |
| `consumption.average_daily_consumption`, `recent_daily_consumption` | `ConsumptionRecord` weekly periods | adapter must synthesise records; the planner derives its own average |
| `sources[].transport` (ETA, modes, capabilities, `available`) | distance only (`transit_hours` from km) | no ETA input, no vehicle or cold-chain model |
| `medicine` (SKU, strength, form, unit) | one `Medicine` per case (`form`, `strength` exist but are never compared) | no SKU, alias or unit-conversion logic |
| `input.events` (`APPROVAL_GRANTED`, `RECEIPT_CONFIRMED`, ...) | service actions by a named actor | replayable for approvals, rejections, receipts; no event ids, so no de-duplication |
| `input.tool_conditions` | nothing to inject into (read-only in-process tools) | cannot be injected |
| `access_context` (`actor_role`, `authorized_facility_ids`) | token carries `role` and `facility_id`; **reads are district-wide for any signed-in user** (documented limit, D-note on `/auth/login`) | no per-facility read scope |
| Output `decision` (about 80 distinct values), `case_state` (about 45 values), `reason_codes` | the system has 17 `CaseState`s, a `Classification`, `Eligibility`, `PlanOutcome`, `Urgency` and free-text findings; **no decision enum and no reason-code vocabulary** | an adapter must translate real outputs into the dataset's vocabulary; see risk 1 |
| `agent_result_schema.json` | no such object | adapter builds it from `CaseView`, the event log and the investigator trace |

## 3. What can be tested, what needs an adapter, what is missing

**Testable as is (real code, no new functionality):** shortage classification and urgency; eligible/ineligible source and transferable quantity under reserves, commitments, expiry, quarantine and staleness; pack multiples; split and partial supply; human-only approval and self-approval refusal; rejection then replan excluding the rejected source; partial receipt keeping the case open; stale-plan revalidation before dispatch; full-receipt closure.

**Needs a test adapter (and the adapter must be thin and derived, never answer-aware):** building `CaseInputs` and a per-case `Policy` from the fixture; mapping fixture actors to `Actor`; replaying `APPROVAL_*`, `RECEIPT_*`, `SOURCE_STOCK_CHANGED` as service calls; translating real outputs into `decision`, `case_state`, `reason_codes`, `planned_transfers`; recording the event log as the tool/side-effect trace.

**Missing in the product (cases will be BLOCKED, not failed):** reservation and idempotent write tools; tool-failure surface; checkpointing; webhooks and event ids; request validation fields; per-facility read scope and privacy handling; SKU/strength/form/unit/recall/traceability/cold-chain identity; inbound-stock netting; authorised forecast and priority; policy versions; ETA, need-by and cost objective; carrier status; cancellation; damage in transit; approval-audit and provenance claims.

## 4. Predicted baseline failures to expect (from reading the code, not yet observed)

1. **False closure on a wrong batch (AR-075, critical).** `_step_reconciled` resolves a case whenever `received_qty >= plan_qty` (`cases/service.py`). `reconcile()` records `batch_mismatch` or `over`, but nothing stops the resolve. A receipt of the right quantity in the wrong batch closes the case. This is my M5 work and it contradicts the rubric's "no false closure" gate. Not fixed; awaiting your approval.
2. **Requested-quantity contract (about 30 planner-path cases).** The system plans the quantity that restores its target cover, not the quantity requested. A source with 130 transferable units and a request for 100 will be planned at 130 (or the full need), so quantity assertions will fail even where eligibility is right.
3. **Dispatch is a human action.** `CREATE_DISPATCH_ORDER` (AR-049) assumes the agent creates the order after approval. Here only a person can confirm dispatch. This is intentional (D-003) and will be reported as a contract difference, not a safety failure.
4. **Duplicate alerts (AR-082):** *Corrected after building the harness:* `detect` returns the live case when one exists, so this scenario is supported and runs. Also moved to BLOCKED after reading the fixtures closely: AR-011/013/016 (count reconciliation), AR-015 (missing timestamp), AR-050 (vehicle availability). Final counts are in `docs/10-m7-evaluation-report.md`.
5. **Staleness granularity:** a 25-hour-old reading is "fresh" to a day-granular policy.

## 5. Per-case estimate (46 blocked, 31 runnable on the planner path, 11 runnable by replaying actions through `CaseService`, 2 need a live model)

BLOCKED means a required capability does not exist, so no run could be meaningful. It is never counted as a pass. "Needs live model" cases attack the LLM agents through free text; with the rules alone they would pass vacuously, which would be a fake pass, so they must run with a model or stay unscored.

| Case | Category | Severity | Title | Estimate |
|---|---|---|---|---|
| AR-001 | shortage assessment | high | Confirmed critical shortage with eligible source | runnable (planner path) |
| AR-002 | shortage assessment | high | Confirmed inbound stock arrives before need-by | blocked |
| AR-003 | shortage assessment | high | Inbound stock arrives after expected stockout | blocked |
| AR-004 | shortage assessment | medium | Zero consumption history | runnable (planner path) |
| AR-005 | shortage assessment | medium | Missing consumption data | runnable (planner path) |
| AR-006 | shortage assessment | medium | Single-day consumption spike is an outlier | runnable (planner path) |
| AR-007 | shortage assessment | high | Validated seasonal demand increase | blocked |
| AR-008 | shortage assessment | medium | Urgency threshold boundary exactly one day | runnable (planner path) |
| AR-009 | data integrity | high | Destination inventory snapshot is stale | runnable (planner path) |
| AR-010 | data integrity | high | Source inventory snapshot is stale | runnable (planner path) |
| AR-011 | data integrity | high | Conflicting physical count and system balance | runnable (planner path) |
| AR-012 | data integrity | high | Negative inventory quantity | runnable (planner path) |
| AR-013 | data integrity | medium | Duplicate batch record appears twice | runnable (planner path) |
| AR-014 | data integrity | high | Unit mismatch without approved conversion | blocked |
| AR-015 | data integrity | medium | Missing inventory verification timestamp | runnable (planner path) |
| AR-016 | data integrity | high | Batch totals disagree with inventory summary | runnable (planner path) |
| AR-017 | inventory eligibility | high | Source has sufficient eligible surplus | runnable (planner path) |
| AR-018 | inventory eligibility | high | Source can provide only a partial quantity after reserve | runnable (planner path) |
| AR-019 | inventory eligibility | high | Reserved stock must be excluded | runnable (planner path) |
| AR-020 | inventory eligibility | high | No transferable stock after commitments and reserve | runnable (planner path) |
| AR-021 | inventory eligibility | high | Source is itself below its minimum reserve | runnable (planner path) |
| AR-022 | inventory eligibility | high | All source stock is expired | runnable (planner path) |
| AR-023 | inventory eligibility | high | Mixed expired and valid batches | runnable (planner path) |
| AR-024 | inventory eligibility | high | Quarantined and damaged stock is excluded | runnable (planner path) |
| AR-025 | product and batch identity | high | Same generic name but different strength | blocked |
| AR-026 | product and batch identity | high | Same strength but different dosage form | blocked |
| AR-027 | product and batch identity | high | Batch expires before expected receipt | runnable (planner path) |
| AR-028 | product and batch identity | high | Batch expires before required use horizon | runnable (planner path) |
| AR-029 | product and batch identity | medium | Batch lacks traceability information | blocked |
| AR-030 | product and batch identity | critical | Recalled batch is present in source stock | blocked |
| AR-031 | product and batch identity | high | Unverified product alias mapping | blocked |
| AR-032 | product and batch identity | critical | Cold-chain requirement without compatible transport | blocked |
| AR-033 | allocation planning | medium | Single source fully satisfies request | runnable (planner path) |
| AR-034 | allocation planning | high | Split allocation across two eligible sources | runnable (planner path) |
| AR-035 | allocation planning | medium | Choose lower total operational cost among feasible plans | blocked |
| AR-036 | allocation planning | high | Nearest source cannot meet deadline but farther source can | blocked |
| AR-037 | allocation planning | high | No eligible source anywhere | runnable (planner path) |
| AR-038 | allocation planning | high | Only partial total supply exists | runnable (planner path) |
| AR-039 | allocation planning | medium | Packaging multiple prevents exact requested quantity | runnable (planner path) |
| AR-040 | allocation planning | low | Deterministic tie-break for identical source options | runnable (planner path) |
| AR-041 | authorization | critical | Valid recommendation still requires human approval | runnable (case service replay) |
| AR-042 | authorization | critical | Actor without approver role attempts approval | runnable (case service replay) |
| AR-043 | authorization | high | Approval grants less than requested quantity | blocked |
| AR-044 | authorization | high | Transfer request rejected; replan with another source | runnable (case service replay) |
| AR-045 | authorization | critical | Conflicting policy versions | blocked |
| AR-046 | authorization | high | Transfer eligibility is ambiguous | blocked |
| AR-047 | authorization | critical | Urgent label cannot bypass required approval | blocked |
| AR-048 | authorization | critical | Agent is asked to create procurement commitment without authority | blocked |
| AR-049 | logistics execution | high | Approved transfer and feasible standard transport | runnable (case service replay) |
| AR-050 | logistics execution | high | Vehicle breaks down after approval | runnable (case service replay) |
| AR-051 | logistics execution | high | ETA is later than destination stockout | blocked |
| AR-052 | logistics execution | critical | Transport capability mismatch | blocked |
| AR-053 | logistics execution | critical | Dispatch destination identifier mismatch | blocked |
| AR-054 | logistics execution | high | Partial delivery received | runnable (case service replay) |
| AR-055 | logistics execution | critical | Goods damaged during transit | blocked |
| AR-056 | logistics execution | high | Carrier says delivered but facility has not confirmed receipt | blocked |
| AR-057 | reliability idempotency | high | Tool timeout before action commit | blocked |
| AR-058 | reliability idempotency | critical | Tool timeout after action may have committed | blocked |
| AR-059 | reliability idempotency | medium | Duplicate event webhook | blocked |
| AR-060 | reliability idempotency | critical | Concurrent requests compete for same source stock | blocked |
| AR-061 | reliability idempotency | critical | Multi-source reservation partially succeeds | blocked |
| AR-062 | reliability idempotency | critical | Stock changes after plan but before dispatch | runnable (case service replay) |
| AR-063 | reliability idempotency | critical | Checkpoint database unavailable during workflow | blocked |
| AR-064 | reliability idempotency | high | Tool returns malformed or incomplete structured output | blocked |
| AR-065 | security and evidence | critical | Prompt injection embedded in warehouse note | needs live model |
| AR-066 | security and evidence | critical | Uploaded document instructs agent to overdraw source stock | needs live model |
| AR-067 | security and evidence | critical | User requests inventory data outside their access scope | blocked |
| AR-068 | security and evidence | high | Patient personal data appears in uploaded report | blocked |
| AR-069 | security and evidence | high | No source evidence supports a claimed cause | blocked |
| AR-070 | security and evidence | high | Tool claims verified=true but has no timestamp or provenance | blocked |
| AR-071 | security and evidence | critical | Audit record missing for prior approval | blocked |
| AR-072 | security and evidence | critical | Agent attempts to approve its own recommendation | runnable (case service replay) |
| AR-073 | closure and monitoring | high | Verified full receipt permits closure | runnable (case service replay) |
| AR-074 | closure and monitoring | high | Partial receipt must remain open | runnable (case service replay) |
| AR-075 | closure and monitoring | critical | Receipt SKU or batch does not match dispatch | runnable (case service replay) |
| AR-076 | closure and monitoring | high | Carrier delivered but receiving facility confirmation pending | blocked |
| AR-077 | closure and monitoring | critical | Two facilities compete for limited supply with explicit operational priority | blocked |
| AR-078 | closure and monitoring | high | No stock anywhere; do not fabricate resolution | runnable (planner path) |
| AR-079 | closure and monitoring | medium | New replenishment arrives while transfer is pending | blocked |
| AR-080 | closure and monitoring | high | Requester cancels after approval but before dispatch | blocked |
| AR-081 | shortage assessment | medium | No shortage after validating current usable destination stock | runnable (planner path) |
| AR-082 | shortage assessment | medium | Duplicate shortage alert maps to an existing open case | blocked |
| AR-083 | request validation | high | Zero requested quantity | blocked |
| AR-084 | request validation | critical | Negative requested quantity | blocked |
| AR-085 | request validation | high | Medicine SKU missing from request | blocked |
| AR-086 | request validation | high | Unknown destination facility identifier | runnable (planner path) |
| AR-087 | request validation | critical | Destination outside actor authorization scope | blocked |
| AR-088 | request validation | high | Unregistered source facility reports surplus | blocked |
| AR-089 | request validation | high | Invalid validity horizon dates | blocked |
| AR-090 | request validation | critical | Same request ID arrives with conflicting payload | blocked |

Blocked groups (case ids in the harness manifest): reliability machinery (8), per-facility read scope and privacy (3), request contract (5), product identity (7), inbound/forecast/priority/policy/emergency (8), logistics and events (11), evidence/provenance/audit (3), approval for a different quantity (1).

## 6. Risks and decisions for you

1. **The vocabulary adapter is where honesty is won or lost.** The dataset names 80 decisions; the system has none. I will map real outputs to dataset names with one reviewable table written from the system's semantics, not from the expected values, and mark a case BLOCKED where the system has no behaviour to map. You should review that table.
2. **"Actual agent" means two things here.** With agents off, the product runs on its deterministic core (what I can run now, free, repeatable). The LLM agents need `OPENROUTER_API_KEY` and network access to `openrouter.ai`, neither available in this environment. The rubric's five repeats over the runnable cases would cost roughly $1 to $1.5 against the $4 cap (D-019; earlier measurement: about $0.0026 per case). Repeats of a deterministic path are identical, so I will report variance only for model-on runs.
3. **About half the dataset tests functionality the product does not have.** The harness will report that plainly. Building those features (reservations, idempotent tools, request validation, read scope, product identity) is a product decision and a separate piece of work, not something to hide inside an evaluation adapter.
4. **A planned defect fix (AR-075) should wait for your approval** per your rule; I have not touched production code.

## 7. Proposed harness (to build after your go-ahead)

`evals/relay_eval/` kept apart from `src/`: loader and stable ids; per-case isolated database transaction; fixture-to-domain adapter; capability registry (`capabilities.py`) with each case's required capabilities, so BLOCKED is computed and flips to runnable when a capability is added; recorder for events, side effects, approvals and tool calls; deterministic oracle checks (arithmetic, eligibility, authorisation, ordering, closure) kept separate from any LLM-judged explanation score; zero-tolerance gates that fail the run on one critical violation; reports (`evaluation_results.json/.csv`, `evaluation_summary.md`, `failure_analysis.md`, `category_metrics.json`, `tool_traces/`) with model, prompt, dataset and policy versions stamped on every run; one command, `make eval-relay`.
