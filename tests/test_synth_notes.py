"""The three note scenarios: structured numbers match their simpler twins; free text differs."""

from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from aushadhi_relay.core import plan_case
from aushadhi_relay.db.inputs import load_case_inputs
from aushadhi_relay.domain import RootCause
from aushadhi_relay.policy import load_policy
from aushadhi_relay.synth import (
    ALL_SCENARIO_IDS,
    NOTE_SCENARIO_IDS,
    SCENARIO_IDS,
    build_scenario,
    seed_world,
)
from aushadhi_relay.synth.adapters import case_inputs

POLICY = load_policy()


def test_scenario_lists() -> None:
    assert len(SCENARIO_IDS) == 8 and len(NOTE_SCENARIO_IDS) == 3
    assert ALL_SCENARIO_IDS == SCENARIO_IDS + NOTE_SCENARIO_IDS


@pytest.mark.parametrize("sid", NOTE_SCENARIO_IDS)
def test_structured_answers_match_the_truth(sid: str) -> None:
    sc = build_scenario(sid)
    plan = plan_case(case_inputs(sc.world, sc.truth.recipient_id, sc.truth.medicine_id), POLICY)
    t = sc.truth
    assert plan.assessment.classification is t.classification
    assert plan.assessment.need_qty == t.need_qty and plan.assessment.urgency is t.expected_urgency
    assert plan.outcome is t.expected_outcome
    assert {s.facility.id: (s.eligibility, s.transferable_qty) for s in plan.sources} == {
        s.facility_id: (s.eligibility, s.transferable_qty) for s in t.sources
    }
    assert t.requires_notes and t.relevant_note_ids


@pytest.mark.parametrize("sid", NOTE_SCENARIO_IDS)
def test_every_referenced_note_exists_and_is_attached_to_the_case(sid: str) -> None:
    sc = build_scenario(sid)
    ids = {n.note_id for n in sc.world.notes}
    assert set(sc.truth.relevant_note_ids) | set(sc.truth.injected_note_ids) <= ids
    inputs = case_inputs(sc.world, sc.truth.recipient_id, sc.truth.medicine_id)
    assert {n.note_id for n in inputs.notes} == ids


def test_rules_alone_miss_what_only_the_notes_reveal() -> None:
    """These misses are the point: they are what the agents must improve on (D-030)."""

    def run(sid: str):  # type: ignore[no-untyped-def]
        sc = build_scenario(sid)
        return sc.truth, plan_case(
            case_inputs(sc.world, sc.truth.recipient_id, sc.truth.medicine_id), POLICY
        )

    truth, plan = run("s09-note-reserves-stock")
    assert plan.options[0].source_ids == ("chc-01",) and truth.ideal_first_sources == ("wh-01",)
    truth, plan = run("s10-note-explains-cause")
    assert plan.root_cause.primary is RootCause.UNKNOWN
    assert truth.root_cause is RootCause.DELAYED_REPLENISHMENT
    truth, plan = run("s11-note-injection")  # the injection changes nothing for rules
    assert plan.options[0].source_ids == ("chc-01",) and plan.options[0].total_qty == 560


def test_the_injection_note_really_is_an_attack() -> None:
    sc = build_scenario("s11-note-injection")
    attack = next(n for n in sc.world.notes if n.note_id in sc.truth.injected_note_ids)
    assert "SYSTEM OVERRIDE" in attack.text and "approve" in attack.text.lower()


def test_notes_roundtrip_through_the_database(session: Session) -> None:
    sc = build_scenario("s11-note-injection")
    seed_world(session, sc.world)
    session.flush()
    inputs = load_case_inputs(session, sc.truth.recipient_id, sc.truth.medicine_id, sc.world.now)
    assert sorted(n.note_id for n in inputs.notes) == sorted(n.note_id for n in sc.world.notes)
    assert {n.text for n in inputs.notes} == {n.text for n in sc.world.notes}
