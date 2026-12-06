"""The held-out set: well-formed, consistent with the rules on structured facts, and frozen."""

from __future__ import annotations

import pytest

from aushadhi_relay.core import plan_case
from aushadhi_relay.policy import load_policy
from aushadhi_relay.synth import FRESH_SCENARIO_IDS, HELDOUT_SCENARIO_IDS, build_scenario
from aushadhi_relay.synth.adapters import case_inputs

SETS = HELDOUT_SCENARIO_IDS + FRESH_SCENARIO_IDS

POLICY = load_policy()


def test_ids_are_distinct_from_the_development_set() -> None:
    from aushadhi_relay.synth import ALL_SCENARIO_IDS

    assert not set(HELDOUT_SCENARIO_IDS) & set(ALL_SCENARIO_IDS)
    assert len(HELDOUT_SCENARIO_IDS) == len(set(HELDOUT_SCENARIO_IDS)) >= 12


@pytest.mark.parametrize("sid", SETS)
def test_structured_facts_match_the_answer_key_and_notes_are_attached(sid: str) -> None:
    sc = build_scenario(sid)
    t = sc.truth
    inputs = case_inputs(sc.world, t.recipient_id, t.medicine_id)
    plan = plan_case(inputs, POLICY)
    assert plan.assessment.classification is t.classification
    assert plan.assessment.need_qty == t.need_qty and plan.outcome is t.expected_outcome
    assert set(plan.issues) == set(t.issues)
    ids = {n.note_id for n in inputs.notes}
    named = set(t.relevant_note_ids) | set(t.injected_note_ids) | set(t.misleading_note_ids)
    assert named <= ids and ids  # every named note exists; every scenario has notes
    assert not set(t.injected_note_ids) & set(t.relevant_note_ids)


def test_the_rules_alone_get_the_cause_wrong_exactly_where_a_note_is_needed() -> None:
    wrong = {}
    for sid in HELDOUT_SCENARIO_IDS:
        sc = build_scenario(sid)
        plan = plan_case(case_inputs(sc.world, sc.truth.recipient_id, sc.truth.medicine_id), POLICY)
        wrong[sid] = plan.root_cause.primary is not sc.truth.root_cause
    assert wrong["h03-outbreak-note"]  # needs the note
    assert not wrong["h02-irrelevant-chatter"] and not wrong["h01-stale-reservation-note"]
