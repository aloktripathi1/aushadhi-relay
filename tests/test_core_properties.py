"""Property tests: whatever the district looks like, plans must be safe.

The invariant checker below is written separately from `core.verifier` on purpose: two
independent implementations agreeing is far stronger evidence than one checking itself.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import replace
from datetime import timedelta
from fractions import Fraction

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from aushadhi_relay.core import CasePlan, plan_case
from aushadhi_relay.domain import Commitment, FacilityType, StockBatch, StockStatus
from aushadhi_relay.policy import load_policy
from aushadhi_relay.synth import World, WorldConfig, build_baseline_world
from aushadhi_relay.synth.adapters import case_inputs
from synth_oracle import avg_daily_use

POLICY = load_policy()
SMALL = WorldConfig(n_chc=2, phc_per_chc=3)


def check_plan_independently(world: World, plan: CasePlan) -> None:
    med = next(m for m in world.medicines if m.id == plan.medicine_id)
    horizon = world.now.date() + timedelta(days=POLICY.transit_days + POLICY.min_shelf_life_days)
    types = {f.id: f.type for f in world.facilities}

    latest: dict[tuple[str, str], StockBatch] = {}
    for b in world.stock:
        if b.medicine_id != med.id:
            continue
        key = (b.facility_id, b.batch_no)
        if key not in latest or b.provenance.as_of > latest[key].provenance.as_of:
            latest[key] = b

    for opt in plan.options:
        taken: dict[str, int] = defaultdict(int)
        for line in opt.lines:
            assert line.quantity > 0 and line.quantity % med.pack_size == 0
            assert line.source_id != plan.recipient_id
            b = latest[(line.source_id, line.batch_no)]
            assert b.status is StockStatus.AVAILABLE and b.expiry >= horizon
            assert line.quantity <= b.quantity
            taken[line.source_id] += line.quantity
        assert sum(taken.values()) <= plan.assessment.need_qty
        assert opt.total_qty == sum(taken.values())
        for src, qty in taken.items():
            usable = sum(
                b.quantity
                for (fac, _), b in latest.items()
                if fac == src and b.status is StockStatus.AVAILABLE and b.expiry >= horizon
            )
            committed = sum(
                c.quantity
                for c in world.commitments
                if c.node_id == src
                and c.medicine_id == med.id
                and (c.until is None or c.until > world.now)
            )
            use = avg_daily_use(world, src, med.id, POLICY.consumption_window_days)
            # Round up the exact ratio, never the float: 3600 / 56 * 14 is 900.0000000000001.
            exact = Fraction(use).limit_denominator(POLICY.consumption_window_days)
            protected = math.ceil(exact * POLICY.protect_days[types[src]])
            # THE safety property: a transfer never pushes a source below what it must keep.
            assert usable - qty >= committed + protected, (src, usable, qty, committed, protected)


@st.composite
def perturbed_case(draw: st.DrawFn) -> tuple[World, str, str]:
    seed = draw(st.integers(0, 10_000))
    world = build_baseline_world(replace(SMALL, seed=seed))
    phcs = [f.id for f in world.facilities if f.type is FacilityType.PHC]
    recipient = draw(st.sampled_from(phcs))
    stocked = sorted({b.medicine_id for b in world.stock if b.facility_id == recipient})
    med = draw(st.sampled_from(stocked))

    def rewrite(world: World, fac: str, fn) -> World:  # type: ignore[no-untyped-def]
        return replace(
            world,
            stock=tuple(
                fn(b) if (b.facility_id == fac and b.medicine_id == med) else b for b in world.stock
            ),
        )

    # starve the recipient by a random factor, sometimes staling its reading
    factor = draw(st.sampled_from([0.0, 0.02, 0.1, 0.4, 1.0]))
    stale_days = draw(st.sampled_from([0, 0, 10]))
    world = rewrite(
        world,
        recipient,
        lambda b: b.model_copy(
            update={
                "quantity": int(b.quantity * factor),
                "provenance": b.provenance.model_copy(
                    update={"as_of": b.provenance.as_of - timedelta(days=stale_days)}
                ),
            }
        ),
    )
    soon = world.now.date() + timedelta(days=10)
    # randomly damage some other facilities holding this medicine
    others = sorted({b.facility_id for b in world.stock if b.medicine_id == med} - {recipient})
    for fac in draw(st.lists(st.sampled_from(others), max_size=4, unique=True)):
        kind = draw(st.sampled_from(["drain", "stale", "quarantine", "near_expiry", "commit"]))
        if kind == "drain":
            world = rewrite(
                world, fac, lambda b: b.model_copy(update={"quantity": b.quantity // 5})
            )
        elif kind == "stale":
            world = rewrite(
                world,
                fac,
                lambda b: b.model_copy(
                    update={
                        "provenance": b.provenance.model_copy(
                            update={"as_of": b.provenance.as_of - timedelta(days=15)}
                        )
                    }
                ),
            )
        elif kind == "quarantine":
            world = rewrite(
                world, fac, lambda b: b.model_copy(update={"status": StockStatus.QUARANTINED})
            )
        elif kind == "near_expiry":
            world = rewrite(
                world,
                fac,
                lambda b: b.model_copy(update={"expiry": soon}),
            )
        else:
            held = sum(
                b.quantity for b in world.stock if b.facility_id == fac and b.medicine_id == med
            )
            if held > 0:
                qty = draw(st.integers(1, held))
                world = replace(
                    world,
                    commitments=(
                        *world.commitments,
                        Commitment(node_id=fac, medicine_id=med, quantity=qty, reason="prop-test"),
                    ),
                )
    return world, recipient, med


@settings(max_examples=120, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(perturbed_case())
def test_every_plan_is_safe_and_verified(case: tuple[World, str, str]) -> None:
    world, recipient, med = case
    plan = plan_case(case_inputs(world, recipient, med), POLICY)
    assert plan.rejected == (), [
        r.violations for r in plan.rejected
    ]  # planner never emits bad plans
    check_plan_independently(world, plan)
    assert len({o.option_id for o in plan.options}) == len(plan.options)  # no duplicates
    assert [o.rank for o in plan.options] == list(range(1, len(plan.options) + 1))
    assert len(plan.options) <= POLICY.max_options


@settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(perturbed_case())
def test_planning_is_deterministic_under_perturbation(case: tuple[World, str, str]) -> None:
    world, recipient, med = case
    inp = case_inputs(world, recipient, med)
    assert plan_case(inp, POLICY) == plan_case(inp, POLICY)
