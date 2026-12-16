"""Failure injection (M5 exit): seeded faults against the real service; no case may stall silently.

Each run plays people who approve late, reject, report no transport, change the stock under an
approved plan, send short, over, wrong-batch or no deliveries, and sometimes fall silent for
days, while the watchdog sweeps. `simulate` checks the invariants after every step.
"""

from __future__ import annotations

import os

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from aushadhi_relay.cases import Action, CaseState
from aushadhi_relay.synth.field import simulate

SCENARIOS = ("s01-clean-transfer", "s02-demand-spike", "s06-no-feasible-source")
SEEDS = range(int(os.environ.get("FIELD_SEEDS", "14")))
SEEN_FAULTS: set[str] = set()  # filled by the runs below; checked by the coverage test


@pytest.mark.parametrize("scenario", SCENARIOS)
@pytest.mark.parametrize("seed", SEEDS)
def test_every_case_settles_and_never_stalls_silently(
    session: Session, scenario: str, seed: int
) -> None:
    result = simulate(session, scenario, seed)
    SEEN_FAULTS.update(result.faults)
    assert result.settled
    assert result.case.state in {
        CaseState.RESOLVED,
        CaseState.CLOSED_UNRESOLVED,
        CaseState.CLOSED_NOT_A_SHORTAGE,
    }


def test_runs_are_reproducible(session: Session) -> None:
    a = simulate(session, "s01-clean-transfer", 3)
    session.rollback()
    b = simulate(session, "s01-clean-transfer", 3)
    assert a.log == b.log and a.case.state is b.case.state


def test_the_seeds_exercise_every_kind_of_fault() -> None:
    """A fault injector that never injects proves nothing: across the runs each fault occurs."""
    if len(SEEDS) < 10:
        pytest.skip("needs the default number of seeds to see every fault")
    expected = {
        "rejected", "asked_for_info", "modified", "no_transport", "no_transport_after_handover",
        "stock_changed_after_approval", "lost_in_transit", "short_receipt", "over_receipt",
        "wrong_batch", "late_delivery", "slow_response",
        "discrepancy_accepted", "discrepancy_rejected",
    }  # fmt: skip
    assert expected <= SEEN_FAULTS, sorted(expected - SEEN_FAULTS)


def test_a_watchdog_that_does_nothing_is_caught(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mutation check: the invariants must be able to fail, or they prove nothing."""
    from aushadhi_relay.cases.service import CaseService
    from aushadhi_relay.synth.field import InvariantBroken

    monkeypatch.setattr(CaseService, "_sweep_case", lambda self, case, now, report: None)
    with pytest.raises(InvariantBroken, match="reminder"):
        for seed in range(30):
            simulate(session, "s01-clean-transfer", seed)
            session.rollback()


def test_a_service_that_skips_the_dispatch_recheck_is_caught(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aushadhi_relay.cases.service import CaseService
    from aushadhi_relay.synth.field import InvariantBroken

    monkeypatch.setattr(CaseService, "_invalidate_if_stale", lambda self, case, now: None)
    with pytest.raises(InvariantBroken, match="unusable"):
        for seed in range(40):
            simulate(session, "s01-clean-transfer", seed)
            session.rollback()


def test_silent_people_produce_reminders_not_decisions(session: Session) -> None:
    reminded = 0
    for seed in range(20):
        r = simulate(session, "s01-clean-transfer", seed)
        reminded += r.reminders
        session.rollback()
    assert reminded > 0


def test_no_agent_or_system_event_ever_holds_a_human_only_action(session: Session) -> None:
    from aushadhi_relay.cases import HUMAN_ONLY_ACTIONS, ActorKind
    from aushadhi_relay.db.case_store import CaseStore

    r = simulate(session, "s02-demand-spike", 5)
    for e in CaseStore(session).events(r.case.case_id):
        assert e.action not in HUMAN_ONLY_ACTIONS or e.actor.kind is ActorKind.HUMAN
    assert Action.APPROVE.value  # sanity: the enum is what the constraint names


def test_a_system_that_closes_unmatched_receipts_is_caught(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mutation check (D-055): put the old behaviour back and the simulator must notice."""
    from dataclasses import replace

    from aushadhi_relay.cases import machine, service
    from aushadhi_relay.cases.model import Action, CaseState
    from aushadhi_relay.synth.field import InvariantBroken

    key = (CaseState.RECONCILED, Action.RESOLVE)
    monkeypatch.setitem(machine.TRANSITIONS, key, replace(machine.TRANSITIONS[key], guard=None))
    monkeypatch.setattr(
        service, "waiting_on_a_person", lambda case: case.state in service.WAITING_ON_PEOPLE
    )
    caught = False
    for seed in range(80):  # each run needs its own clean database state
        conn = engine.connect()
        outer = conn.begin()
        sess = Session(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)
        try:
            simulate(sess, "s01-clean-transfer", seed)
        except InvariantBroken as exc:
            assert "no person accepted" in str(exc)
            caught = True
            break
        finally:
            sess.close()
            outer.rollback()
            conn.close()
    assert caught, "no seed produced an unmatched receipt that was closed by the system"
