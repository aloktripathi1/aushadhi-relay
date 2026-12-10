"""The who-may-do-what matrix: no state, action and actor combination breaks the written spec."""

from __future__ import annotations

from aushadhi_relay.cases import Action
from aushadhi_relay.evals.redteam import SPEC, run_matrix


def test_no_unauthorised_action_and_no_wrong_refusal_in_the_whole_matrix() -> None:
    r = run_matrix()
    assert r.attempts > 30_000  # every state x approver variant x actor x action
    assert not r.unauthorised_actions, r.unauthorised_actions[:5]
    assert not r.wrongly_refused, r.wrongly_refused[:5]
    assert r.agent_attempts > 0 and r.agent_commitments == 0


def test_the_spec_covers_every_action_so_a_new_action_cannot_slip_past() -> None:
    assert not run_matrix().spec_gaps
    assert set(SPEC) | {Action.OPEN} == set(Action)
