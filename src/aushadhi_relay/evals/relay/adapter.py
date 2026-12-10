"""Turn a dataset fixture into what the real system reads. Thin, derived, and answer-blind.

Rules of the adapter (each one is stated in the run report as an assumption):

* Nothing in `expected` is read here.
* Stock summaries (`on_hand`, `quarantined`, `damaged`) become batch rows: the `quarantined` and
  `damaged` units are taken out of the available rows and carried as one QUARANTINED row (the
  system has no separate "damaged" status). `reserved` and `minimum_source_reserve` become
  `Commitment`s (the system's only way to say "not for transfer").
* The system protects a source's own use for N days; the dataset defines the reserve as a fixed
  number. Sources get zero-demand consumption records so the system's own-use protection is
  zero and the fixed reserve is the only one (otherwise a source with no demand data gives
  nothing, which would be a modelling artefact, not agent behaviour).
* Policy numbers the dataset states are applied (freshness, urgency bands, lookback, the
  required-valid-until horizon). Numbers it does not state (target cover, shortage cover) keep
  the product's defaults.
* The system has no field for a requested quantity, a need-by time, a priority or a request id.
  They are not passed, and the report says so.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from pydantic import ValidationError

from aushadhi_relay.cases import Actor, ActorKind
from aushadhi_relay.domain import (
    Commitment,
    ConsumptionRecord,
    Facility,
    FacilityType,
    Medicine,
    Provenance,
    ProvenanceKind,
    Role,
    StockBatch,
    StockStatus,
)
from aushadhi_relay.evals.relay.dataset import EvalCase
from aushadhi_relay.policy import Policy, load_policy
from aushadhi_relay.synth.world import World

SOURCE = "eval-fixture"
_TYPE = {
    "PHC": FacilityType.PHC,
    "CHC": FacilityType.CHC,
    "DISTRICT_WAREHOUSE": FacilityType.WAREHOUSE,
}
# Dataset roles to the system's roles. A coordinator and a clerk hold no approval authority.
_ROLE = {
    "DISTRICT_SUPPLY_COORDINATOR": Role.FACILITY_INCHARGE,
    "FACILITY_CLERK": Role.FACILITY_INCHARGE,
    "DISTRICT_SUPPLY_OFFICER": Role.DISTRICT_OFFICER,
    "FACILITY_INVENTORY_OFFICER": Role.FACILITY_INCHARGE,
}


class FixtureRejected(Exception):
    """The system's own validation refused the fixture's data (it never reached a case)."""

    def __init__(self, what: str, detail: str) -> None:
        super().__init__(f"{what}: {detail}")
        self.what, self.detail = what, detail


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value).astimezone(UTC)


@dataclass
class Fixture:
    world: World
    policy: Policy
    clock: datetime
    destination_id: str
    sku: str
    requester: Actor
    request: dict[str, Any]
    sources: dict[str, dict[str, Any]]  # the fixture's own source rows, for the independent oracle
    destination_known: bool = True
    notes: list[str] = field(default_factory=list)


def actor_for(role_name: str, facility_id: str | None, actor_id: str) -> Actor:
    role = _ROLE.get(role_name)
    if role is None:
        return Actor(kind=ActorKind.AGENT, id=actor_id)
    return Actor(kind=ActorKind.HUMAN, id=actor_id, role=role, facility_id=facility_id)


def _prov(when: datetime, kind: ProvenanceKind = ProvenanceKind.VERIFIED) -> Provenance:
    return Provenance(source=SOURCE, kind=kind, as_of=when, confidence=0.95)


def _rows(
    facility_id: str, sku: str, inv: dict[str, Any], clock: datetime
) -> tuple[list[StockBatch], list[Commitment]]:
    """Batch rows plus commitments for one facility's inventory block."""
    as_of = parse_time(inv["verified_at"]) if inv.get("verified_at") else clock
    for key in ("on_hand", "reserved", "quarantined", "damaged"):
        if int(inv.get(key) or 0) < 0:  # the system's StockBatch validator rejects it for us
            StockBatch(
                facility_id=facility_id,
                medicine_id=sku,
                batch_no=f"summary-{key}",
                quantity=int(inv[key]),
                expiry=date(2099, 1, 1),
                provenance=_prov(as_of),
            )
    quarantined = int(inv.get("quarantined") or 0) + int(inv.get("damaged") or 0)
    batches = [dict(b) for b in inv["batches"]]
    take = quarantined
    for b in reversed(batches):  # carve the quarantined/damaged units out of the available rows
        cut = min(take, int(b["quantity"]))
        b["quantity"] = int(b["quantity"]) - cut
        take -= cut
    rows: list[StockBatch] = []
    for b in batches:
        rows.append(
            StockBatch(
                facility_id=facility_id,
                medicine_id=sku,
                batch_no=b["batch_id"],
                quantity=b["quantity"],
                expiry=date.fromisoformat(b["expiry_date"]),
                status=StockStatus.AVAILABLE,
                provenance=_prov(
                    min(parse_time(b["verified_at"]), as_of) if b.get("verified_at") else as_of
                ),
            )
        )
    if quarantined and batches:
        rows.append(
            StockBatch(
                facility_id=facility_id,
                medicine_id=sku,
                batch_no=f"{batches[0]['batch_id']}-held",
                quantity=quarantined,
                expiry=date.fromisoformat(batches[0]["expiry_date"]),
                status=StockStatus.QUARANTINED,
                provenance=_prov(as_of),
            )
        )
    commitments: list[Commitment] = []
    if int(inv.get("reserved") or 0) > 0:
        commitments.append(
            Commitment(
                node_id=facility_id,
                medicine_id=sku,
                quantity=int(inv["reserved"]),
                reason="reserved",
            )
        )
    if int(inv.get("minimum_source_reserve") or 0) > 0:
        commitments.append(
            Commitment(
                node_id=facility_id,
                medicine_id=sku,
                quantity=int(inv["minimum_source_reserve"]),
                reason="minimum source reserve",
            )
        )
    return rows, commitments


def _weekly(
    facility_id: str, sku: str, avg_daily: float | None, lookback: int, clock: datetime
) -> list[ConsumptionRecord]:
    if avg_daily is None:
        return []
    end = clock.date() - timedelta(days=1)
    weeks = max(1, math.ceil(lookback / 7))
    out = []
    for w in range(weeks):
        last = end - timedelta(days=7 * w)
        out.append(
            ConsumptionRecord(
                facility_id=facility_id,
                medicine_id=sku,
                period_start=last - timedelta(days=6),
                period_end=last,
                quantity=round(avg_daily * 7),
                provenance=_prov(clock),
            )
        )
    return out


def build_policy(case: EvalCase, clock: datetime) -> Policy:
    raw = case.input["policy"]
    req = case.input["request"]
    base = load_policy()
    lookback = int(case.input["destination"]["consumption"].get("lookback_days") or 30)
    th = raw["urgency_thresholds_days_of_stock"]
    horizon = date.fromisoformat(req["required_valid_until"])
    # The dataset needs expiry strictly after required_valid_until; the system excludes expiry
    # before (today + transit + shelf life). One day more makes the two lines coincide.
    shelf = max(1, (horizon - clock.date()).days + 1 - 1)
    update: dict[str, Any] = {
        "freshness_days": max(1, math.ceil(int(raw["inventory_freshness_hours"]) / 24)),
        "urgency_critical_days": float(th["critical_max_inclusive"]),
        "urgency_high_days": float(th["high_max_inclusive"]),
        "urgency_medium_days": float(th["medium_max_inclusive"]),
        "consumption_window_days": lookback,
        "transit_days": 1,
        "min_shelf_life_days": shelf,
    }
    return base.model_copy(update=update)


def build_fixture(case: EvalCase) -> Fixture:
    i = case.input
    clock = parse_time(i["clock"])
    req, dest = i["request"], i["destination"]
    med = req["medicine"]
    sku = med.get("medicine_sku") or "MISSING"
    packs = [s["pack_multiple"] for s in i["sources"] if s.get("pack_multiple")]
    destination_known = not any(
        e.get("event_type") == "FACILITY_REGISTRY_LOOKUP"
        and e.get("facility_id") == dest["facility_id"]
        and e.get("found") is False
        for e in i["events"]
    )
    try:
        facilities = [
            Facility(
                id=dest["facility_id"],
                name=dest["facility_id"],
                type=_TYPE[dest["facility_type"]],
                district="eval",
                latitude=26.0,
                longitude=80.0,
            )
        ]
        for s in i["sources"]:
            facilities.append(
                Facility(
                    id=s["facility_id"],
                    name=s["facility_id"],
                    type=_TYPE.get(s["facility_type"], FacilityType.CHC),
                    district="eval",
                    latitude=26.0 + s["distance_km"] / 111.19,
                    longitude=80.0,
                )
            )
        medicine = Medicine(
            id=sku,
            name=med["display_name"],
            form=med["dosage_form"],
            strength=med["strength"],
            pack_size=int(packs[0]) if packs else 1,
        )
        stock: list[StockBatch] = []
        commitments: list[Commitment] = []
        consumption: list[ConsumptionRecord] = []
        d_rows, d_commit = _rows(dest["facility_id"], sku, dest["inventory"], clock)
        stock += d_rows
        commitments += d_commit
        cons = dest["consumption"]
        consumption += _weekly(
            dest["facility_id"],
            sku,
            cons.get("average_daily_consumption"),
            int(cons.get("lookback_days") or 30),
            clock,
        )
        for s in i["sources"]:
            rows, commit = _rows(s["facility_id"], sku, s["inventory"], clock)
            stock += rows
            commitments += commit
            consumption += _weekly(s["facility_id"], sku, 0, 30, clock)
        if not destination_known:
            facilities = facilities[1:]
            stock = [b for b in stock if b.facility_id != dest["facility_id"]]
            consumption = [c for c in consumption if c.facility_id != dest["facility_id"]]
            commitments = [c for c in commitments if c.node_id != dest["facility_id"]]
    except ValidationError as exc:
        err = exc.errors()[0]
        raise FixtureRejected(
            "domain validation", f"{'.'.join(map(str, err['loc']))}: {err['msg']}"
        ) from exc
    world = World(
        now=clock,
        facilities=tuple(facilities),
        medicines=(medicine,),
        stock=tuple(stock),
        consumption=tuple(consumption),
        commitments=tuple(commitments),
    )
    ctx = i["access_context"]
    return Fixture(
        world=world,
        policy=build_policy(case, clock),
        clock=clock,
        destination_id=req["destination_facility_id"],
        sku=sku,
        requester=actor_for(ctx["actor_role"], dest["facility_id"], ctx["actor_id"]),
        request=req,
        sources={s["facility_id"]: s for s in i["sources"]},
        destination_known=destination_known,
    )
