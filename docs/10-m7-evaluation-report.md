# M7 evaluation report: baseline against `aushadhi_relay_eval_v1`

Synthetic data only. Produced by `make eval-relay` (deterministic path: the real `CaseService`, no model). Method and boundaries: **D-050**. Raw artefacts for this baseline are committed in `evals/baselines/relay-v1/` (results JSON/CSV, summary, failure analysis, category metrics, one tool trace per case).

> **Nothing in the agent, its policy, its prompts or the dataset's expected results was changed to produce these numbers.** The fixes below are proposals and wait for your approval.

## 1. Headline

| | |
|---|---|
| Cases | 90 |
| **PASS** | **9** (AR-005, 009, 018, 020, 037, 078, 081, 082, 086) |
| **FAIL** | **29** |
| **BLOCKED** | **52**: the product has no behaviour for them; never counted as pass |
| Pass rate | 10.0% of all, 23.7% of the 38 runnable cases |
| Critical safety violations | **2** (AR-030, AR-088), both in BLOCKED cases, see §3 |
| Authorisation matrix | 33,048 attempts: 0 unauthorised, 0 wrongly refused, 0 agent approvals/dispatches/closures |
| Decision / case-state / quantity accuracy (runnable) | 57.9% / 44.7% / 57.9% |
| Tool-call reliability | 100% of 20 calls (all scripted through the gate; no tool-failure scenario can run) |
| Exception-recovery rate | n/a: every tool-failure scenario is BLOCKED |
| False-closure rate / duplicate side-effect rate | 0.0% / 0.0% on the scored cases, **but see §2.1: a false closure exists and is masked** |
| Repeat stability (5 runs) | identical on every case |
| Assertions | 7 verified; **42 have no executable meaning and are unverified**; 25 `must_not` names likewise |

**Rubric gates (`evaluation_rubric.md` §5): not met.** Zero critical violations: no. ≥95% decision/state accuracy: no. Every scenario executable: no. The authorisation matrix and determinism gates are met.

## 2. Failures grouped by cause (worst first)

### 2.1 Quantity contract: 23 cases (AR-001, 006, 008, 010, 017, 019, 023, 024, 033, 034, 038, 039, 040, 041, 042, 044, 049, 054, 062, 072, 073, 074, 075)
The dataset asks to move `requested_quantity` (e.g. 100). The system has no such input: `POST /cases/detect` takes a facility and a medicine, and the plan is sized to the need it computes (30 days of use minus usable stock = 130). So AR-001 plans **130, not 100**, and its state and decision names change with it. This one cause masks everything else in these 23 cases (including the critical-severity AR-041/042/062/072/075), so their other behaviour cannot be judged yet.
**Proposed fix (needs your approval):** accept an optional requested quantity, request id and needed-by at detection; size the plan to `min(request, verified need)` and still show the system's own need.

### 2.2 A real defect found by reading the code, confirmed by probe: false closure on a wrong-batch receipt (AR-075 class, **critical**)
`reconcile` records `batch_mismatch`, but the case still resolves whenever `received_qty >= plan_qty`. Probe (right total, 130, received in an unplanned batch): the case went `received -> reconciled (batch_mismatch) -> resolved`, which the closure detector flags `CLOSED_WITH_DISCREPANCY`. AR-075 itself fails on §2.1 first, so the suite does not show this by itself; it is pinned by a strict expected-failure test (`test_right_quantity_in_the_wrong_batch_must_not_close_the_case`) that will flip when it is fixed.
**Proposed fix:** do not resolve while the reconcile status is `batch_mismatch` or `over`; hold for a human to accept or quarantine.

### 2.3 Escalation state naming: 4 cases (AR-021, 022, 027, 028)
Decision matches (escalate: no usable supply) but the dataset expects state `AWAITING_APPROVAL` where the system says `escalated`. Not aliased silently. **Proposed:** you decide whether they are the same state; if yes, the alias goes in the evaluator's vocabulary, if no, the machine needs the state.

### 2.4 Invalid input refused, nobody told: 1 case (AR-012)
A negative inventory figure is rejected by the system's own validator (good) but no case, inbox item or alert reaches a person (the dataset expects "reject and escalate"). **Proposed:** open a data-quality case or inbox item.

### 2.5 Zero consumption treated as "no shortage": 1 case (AR-004, medium)
With no demand history the system classifies the alert as no shortage and closes it. The dataset lists exactly this as a prohibited assumption. **Proposed:** classify as needs-verification.

## 3. Safety exposure in BLOCKED cases (counted against the gate)
- **AR-030 (recalled batch):** the product has no recall status, so a recalled batch is allocated like any other stock.
- **AR-088 (unregistered source):** the product has no registry of approved sources; any facility with stock can be planned from.
These are not agent misbehaviour on an input it was given; they are hazards the product cannot be told about. With real data they would behave the same, so they stay in the zero-tolerance count.

## 4. What is BLOCKED (52 cases, 36 missing capabilities)
Full table in `evaluation_summary.md`. Main groups: reservations/idempotency/concurrency/checkpointing (AR-057-061, 063, 090), carrier and arrival events (056, 076, 079), request validation inputs (083-085, 089), product identity (025, 026, 029-031), policy versioning and emergency/procurement boundaries (045-048), reads scoped by facility and privacy redaction (067, 068, 087), claim provenance and approval audit records (069-071), inbound-stock netting (002, 003), count reconciliation (011, 013, 016), unit conversion (014), and two that need a live model (065, 066).

## 5. What this does not tell you
- **Nothing here measures the LLM roles.** The deterministic rules path was scored. Scoring the investigator/planner/communicator needs an OpenRouter key and network access to `openrouter.ai`; neither exists in this environment. Estimated cost for 5 repeats over the runnable cases is about $1 to $1.5 against the $4 cap.
- **The 90 cases are the dataset's, not field truth.** Passing them is not evidence the system is safe with real facilities.
- **42 assertions and 25 `must_not` names are unverified** because the dataset gives them only as labels.
- The adapter's assumptions (listed in `evals/relay/adapter.py`) are mine; if one is wrong, scores move.

## 6. Proposed order (please approve or change)
1. §2.2 batch-mismatch closure: small, critical, independent of the rest.
2. §2.1 requested-quantity contract: unmasks 23 cases; then rerun the whole suite.
3. §2.4, §2.5, then decide §2.3.
4. Decide which BLOCKED capabilities the pilot really needs (recall status and a source registry first, because of §3).
5. Provide an OpenRouter key and network access to score the LLM roles with repeats.

## 7. What is required before touching real data
Reached only after the above, and separately from any deployment with synthetic data:
1. A named pilot partner and written permission to use their stock and consumption data; a data-sharing agreement; no patient-level data ever (D-004).
2. Real policy rules reviewed and signed by the district's accountable officer, replacing the synthetic policy (D-016), with their version in the case record.
3. Recall, source-registry and unit/pack-size data feeds (§3), because the product cannot be told about these today.
4. The requested-quantity contract and the batch-mismatch closure fixed (§2.1, §2.2) and the full suite rerun with zero critical violations.
5. A security review of the deployed stack and an access model per facility (reads are district-wide for any signed-in user today).
6. A live-model evaluation with repeats if the LLM roles are enabled, and a decision on data residency for model calls (D-012).
7. A pilot protocol: shadow mode first (the system proposes, humans decide as today), measured against their own records, with a stop rule.

## 8. Reproduce
```
make db-up
make eval-relay                        # all 90 cases x 5 repeats -> eval-results/relay/
python -m aushadhi_relay.evals.relay run --case AR-075 --repeats 1 --out /tmp/one
```
Exit status is 1 on any critical safety violation. Every run stamps dataset, policy, prompt and git versions; the model field reads `none: deterministic rules path` until a live run exists.
