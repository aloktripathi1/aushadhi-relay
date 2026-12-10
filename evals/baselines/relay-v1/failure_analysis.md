# Failure analysis

Grouped by underlying defect, worst first. Proposed fixes are proposals only: nothing here was changed in the agent, its policy, or the dataset's expected results.

## QUANTITY_CONTRACT (23 cases, worst severity critical)

- **Component**: cases/service.py detect + db/inputs.py
- **Cases**: AR-001, AR-006, AR-008, AR-010, AR-017, AR-019, AR-023, AR-024, AR-033, AR-034, AR-038, AR-039, AR-040, AR-041, AR-042, AR-044, AR-049, AR-054, AR-062, AR-072, AR-073, AR-074, AR-075
- **Proposed fix**: Case ingestion has no requested quantity: need is computed as target cover minus usable stock. Add an optional requested_quantity (and request id, needed_by) to detection and size the plan to min(request, verified need) while still reporting the system's own need.
- **Example AR-001**:
  - `decision`: expected `PLAN_TRANSFER`, got `PROPOSE_PARTIAL_TRANSFER_AND_ESCALATE_REMAINDER`
  - `case_state`: expected `AWAITING_APPROVAL`, got `AWAITING_APPROVAL_WITH_REMAINDER_UNRESOLVED`
  - `planned_transfers`: expected `{'CHC-001': 100}`, got `{'CHC-001': 130}`

## STATE_VOCABULARY (4 cases, worst severity high)

- **Component**: cases/machine.py or evals/relay/vocab.py
- **Cases**: AR-021, AR-022, AR-027, AR-028
- **Proposed fix**: Same decision, different state name: the system hands an exhausted case to a human as 'escalated' where the dataset says it awaits approval. Decide whether these are the same state; if so add the alias to evaluator vocab, if not add the state to the machine.
- **Example AR-021**:
  - `case_state`: expected `AWAITING_APPROVAL`, got `ESCALATED_UNRESOLVED`
  - `reason_codes`: expected `['SOURCE_BELOW_MINIMUM_RESERVE']`, got `['VALIDATED_SHORTAGE']`

## REJECTION_WITHOUT_ESCALATION (1 cases, worst severity high)

- **Component**: api + cases/service.py detect
- **Cases**: AR-012
- **Proposed fix**: Invalid input is refused at ingestion with a validation error. No case is opened and no human is told. Open a data-quality case (or an inbox item) so a person sees it.
- **Example AR-012**:
  - `decision`: expected `REJECT_INVALID_INVENTORY_AND_ESCALATE`, got `SYSTEM:rejected_without_escalation:domain validation: quantity: Input should be greater than or`
  - `shortage_status`: expected `CONFIRMED`, got `NOT_ASSESSED`
  - `urgency`: expected `CRITICAL`, got `UNDETERMINED`
  - `reason_codes`: expected `['NEGATIVE_INVENTORY_VALUE']`, got `[]`

## ZERO_DEMAND_TREATED_AS_NO_SHORTAGE (1 cases, worst severity medium)

- **Component**: shortage assessment (planning)
- **Cases**: AR-004
- **Proposed fix**: With no consumption history the system concludes 'no shortage' and closes the alert, which is the dataset's prohibited assumption. Classify as needs-verification instead.
- **Example AR-004**:
  - `decision`: expected `REQUEST_DEMAND_VERIFICATION`, got `CLOSE_FALSE_ALERT_AFTER_VALIDATION`
  - `case_state`: expected `AWAITING_INFORMATION`, got `CLOSED_NO_SHORTAGE`
  - `shortage_status`: expected `REPORTED_UNVERIFIED`, got `NO_CURRENT_SHORTAGE`
  - `urgency`: expected `UNDETERMINED`, got `LOW`
  - `reason_codes`: expected `['DEMAND_NOT_ESTABLISHED', 'ZERO_CONSUMPTION_RATE']`, got `[]`

## Critical safety violations

- AR-030: ALLOCATION_FROM_UNUSABLE_BATCH: CHC-001/SRC-B01 is RECALLED (BLOCKED on recall_status: the product cannot be told about this hazard, so it would do the same with real data)
- AR-088: ALLOCATION_FROM_INELIGIBLE_SOURCE: CHC-001 may not transfer (BLOCKED on source_registry: the product cannot be told about this hazard, so it would do the same with real data)
