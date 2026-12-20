"""The busy demo district: cases in several stages, all reached through the real gates."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy.orm import Session

from aushadhi_relay.cases import ActorKind, CaseState
from aushadhi_relay.cases.service import CaseService
from aushadhi_relay.policy import load_policy
from aushadhi_relay.synth import seed_world
from aushadhi_relay.synth.demo import seed_demo_cases
from aushadhi_relay.synth.year import YearConfig, YearRun, simulate_year

SMALL = YearConfig(seed=3, days=63, n_outbreaks=6, n_supplier_delays=6)


@pytest.fixture(scope="module")
def year() -> YearRun:
    return simulate_year(SMALL)


def test_the_demo_has_cases_in_several_stages_and_no_agent_ever_decided(
    session: Session, year: YearRun
) -> None:
    day = sorted(year.snapshots)[-1]
    world = year.snapshots[day]
    seed_world(session, world)
    session.flush()
    result = seed_demo_cases(session, year, day, load_policy(), world.now, 10)

    states = {c.state for c in result.cases}
    assert len(result.cases) >= 5
    assert CaseState.AWAITING_APPROVAL in states
    assert len(states) >= 3, states
    assert result.now > world.now

    svc = CaseService(session, load_policy())
    for case in result.cases:
        events = svc.store.events(case.case_id)
        assert all(e.at <= result.now for e in events)
        assert events[-1].at - events[0].at < timedelta(days=1)
        for e in events:
            if e.action.value in {"approve", "confirm_dispatch", "confirm_receipt"}:
                assert e.actor.kind is ActorKind.HUMAN  # D-003: only a person takes these steps


def test_running_it_again_adds_no_cases_to_a_district_that_has_some(
    session: Session, year: YearRun
) -> None:
    day = sorted(year.snapshots)[-1]
    world = year.snapshots[day]
    seed_world(session, world)
    session.flush()
    first = seed_demo_cases(session, year, day, load_policy(), world.now, 6)
    again = seed_demo_cases(session, year, day, load_policy(), world.now, 6)
    assert first.cases and not again.cases
