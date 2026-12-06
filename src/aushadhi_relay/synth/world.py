"""A synthetic district: facilities, medicines, stock, consumption, orders. Fully deterministic.

Randomness comes only from a local `random.Random(seed)`, and "now" is a parameter, so the same
config always yields the same world (reproducible tests, evals and demos).
"""

from __future__ import annotations

import random
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta

from aushadhi_relay.domain import (
    Commitment,
    ConsumptionRecord,
    Facility,
    FacilityType,
    FieldNote,
    Medicine,
    OrderStatus,
    ProcurementRecord,
    Provenance,
    ProvenanceKind,
    StockBatch,
)
from aushadhi_relay.synth.catalog import CATALOG, MedicineSpec

SOURCE = "synthetic-generator"
DEFAULT_NOW = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
HISTORY_WEEKS = 12


def provenance(now: datetime, lag_days: float = 0.0) -> Provenance:
    """Synthetic provenance for a reading taken `lag_days` ago; older readings are trusted less."""
    confidence = round(max(0.4, 0.97 - 0.06 * lag_days), 3)
    return Provenance(
        source=SOURCE,
        kind=ProvenanceKind.SYNTHETIC,
        as_of=now - timedelta(days=lag_days),
        confidence=confidence,
    )


@dataclass(frozen=True)
class WorldConfig:
    seed: int = 42
    n_chc: int = 5
    phc_per_chc: int = 5
    district: str = "sampleganj"  # a fictional district; no real facility is modelled
    now: datetime = DEFAULT_NOW


@dataclass(frozen=True)
class World:
    """An immutable snapshot of the synthetic district at time `now`."""

    now: datetime
    facilities: tuple[Facility, ...]
    medicines: tuple[Medicine, ...]
    stock: tuple[StockBatch, ...] = ()
    consumption: tuple[ConsumptionRecord, ...] = ()
    commitments: tuple[Commitment, ...] = ()
    procurement: tuple[ProcurementRecord, ...] = ()
    notes: tuple[FieldNote, ...] = ()

    def facility(self, facility_id: str) -> Facility:
        return next(f for f in self.facilities if f.id == facility_id)

    def replace_pair(
        self,
        facility_id: str,
        medicine_id: str,
        *,
        stock: tuple[StockBatch, ...] = (),
        consumption: tuple[ConsumptionRecord, ...] = (),
        commitments: tuple[Commitment, ...] = (),
        procurement: tuple[ProcurementRecord, ...] = (),
    ) -> World:
        """Swap everything we hold for one (facility, medicine) pair for the given records."""

        def other(fid: str, mid: str) -> bool:
            return not (fid == facility_id and mid == medicine_id)

        return replace(
            self,
            stock=tuple(b for b in self.stock if other(b.facility_id, b.medicine_id)) + stock,
            consumption=tuple(c for c in self.consumption if other(c.facility_id, c.medicine_id))
            + consumption,
            commitments=tuple(c for c in self.commitments if other(c.node_id, c.medicine_id))
            + commitments,
            procurement=tuple(p for p in self.procurement if other(p.to_node_id, p.medicine_id))
            + procurement,
        )

    def isolate_medicine(self, medicine_id: str, keep: frozenset[str]) -> World:
        """Remove the medicine's stock, commitments and orders everywhere except at `keep`.

        Scenarios use this so the set of candidate sources is exactly what the ground truth lists.
        """
        return replace(
            self,
            stock=tuple(
                b for b in self.stock if b.medicine_id != medicine_id or b.facility_id in keep
            ),
            commitments=tuple(
                c for c in self.commitments if c.medicine_id != medicine_id or c.node_id in keep
            ),
            procurement=tuple(
                p for p in self.procurement if p.medicine_id != medicine_id or p.to_node_id in keep
            ),
        )


def _round_to_pack(qty: float, pack: int) -> int:
    return max(pack, round(qty / pack) * pack)


def weekly_consumption(
    now: datetime,
    facility_id: str,
    medicine_id: str,
    weekly_qty: list[int],
) -> tuple[ConsumptionRecord, ...]:
    """Weekly records, oldest first; the newest week ends yesterday (relative to `now`)."""
    last_end = now.date() - timedelta(days=1)
    n = len(weekly_qty)
    out: list[ConsumptionRecord] = []
    for i, qty in enumerate(weekly_qty):
        end = last_end - timedelta(days=7 * (n - 1 - i))
        out.append(
            ConsumptionRecord(
                facility_id=facility_id,
                medicine_id=medicine_id,
                period_start=end - timedelta(days=6),
                period_end=end,
                quantity=qty,
                provenance=Provenance(
                    source=SOURCE,
                    kind=ProvenanceKind.SYNTHETIC,
                    as_of=datetime.combine(end, time(23, 59), tzinfo=UTC),
                    confidence=0.9,
                ),
            )
        )
    return tuple(out)


def build_baseline_world(config: WorldConfig | None = None) -> World:
    """Generate a healthy district: every facility holds a sensible amount of what it should."""
    cfg = config or WorldConfig()
    rng = random.Random(cfg.seed)
    now = cfg.now

    facilities = _build_facilities(cfg, rng)
    medicines = tuple(s.medicine for s in CATALOG)

    size = {f.id: round(rng.uniform(0.6, 1.5), 3) for f in facilities}
    stock: list[StockBatch] = []
    consumption: list[ConsumptionRecord] = []
    procurement: list[ProcurementRecord] = []

    children_use: dict[str, float] = {}  # warehouse demand = sum of what the district uses

    for spec in CATALOG:
        for fac in facilities:
            daily = _daily_use(spec, fac, size)
            if fac.type is FacilityType.WAREHOUSE:
                continue
            if daily <= 0:
                continue
            children_use[spec.medicine.id] = children_use.get(spec.medicine.id, 0.0) + daily
            _add_pair(rng, now, spec, fac, daily, stock, consumption, procurement)

    warehouse = next(f for f in facilities if f.type is FacilityType.WAREHOUSE)
    for spec in CATALOG:
        daily = children_use.get(spec.medicine.id, 0.0)
        if daily > 0:
            _add_pair(rng, now, spec, warehouse, daily, stock, consumption, procurement)

    # Order ids are assigned last so they are stable and unique.
    procurement = [
        p.model_copy(update={"order_id": f"ord-{i:05d}"}) for i, p in enumerate(procurement, 1)
    ]
    return World(
        now=now,
        facilities=facilities,
        medicines=medicines,
        stock=tuple(stock),
        consumption=tuple(consumption),
        procurement=tuple(procurement),
    )


def _build_facilities(cfg: WorldConfig, rng: random.Random) -> tuple[Facility, ...]:
    lat0, lon0 = 26.80, 80.90
    out = [
        Facility(
            id="wh-01",
            name="Sampleganj District Medical Store (synthetic)",
            type=FacilityType.WAREHOUSE,
            district=cfg.district,
            latitude=lat0,
            longitude=lon0,
        )
    ]
    for c in range(1, cfg.n_chc + 1):
        chc_id = f"chc-{c:02d}"
        clat, clon = lat0 + rng.uniform(-0.25, 0.25), lon0 + rng.uniform(-0.25, 0.25)
        out.append(
            Facility(
                id=chc_id,
                name=f"CHC Sample-{c} (synthetic)",
                type=FacilityType.CHC,
                district=cfg.district,
                parent_id="wh-01",
                latitude=round(clat, 4),
                longitude=round(clon, 4),
            )
        )
        for p in range(1, cfg.phc_per_chc + 1):
            out.append(
                Facility(
                    id=f"phc-{c:02d}-{p:02d}",
                    name=f"PHC Sample-{c}.{p} (synthetic)",
                    type=FacilityType.PHC,
                    district=cfg.district,
                    parent_id=chc_id,
                    latitude=round(clat + rng.uniform(-0.1, 0.1), 4),
                    longitude=round(clon + rng.uniform(-0.1, 0.1), 4),
                )
            )
    return tuple(out)


def _daily_use(spec: MedicineSpec, fac: Facility, size: dict[str, float]) -> float:
    if fac.type is FacilityType.PHC and FacilityType.PHC in spec.medicine.edl_tiers:
        return spec.daily_use_phc * size[fac.id]
    if fac.type is FacilityType.CHC and FacilityType.CHC in spec.medicine.edl_tiers:
        return spec.daily_use_chc * size[fac.id]
    return 0.0


def _add_pair(
    rng: random.Random,
    now: datetime,
    spec: MedicineSpec,
    fac: Facility,
    daily: float,
    stock: list[StockBatch],
    consumption: list[ConsumptionRecord],
    procurement: list[ProcurementRecord],
) -> None:
    med = spec.medicine
    pack = med.pack_size
    today: date = now.date()

    # --- consumption: 12 weekly records with mild noise
    weekly = [
        max(0, round(daily * 7 * min(1.5, max(0.6, rng.gauss(1.0, 0.12)))))
        for _ in range(HISTORY_WEEKS)
    ]
    consumption.extend(weekly_consumption(now, fac.id, med.id, weekly))

    # --- stock: 1-3 batches (warehouse 2-4) covering a tier-appropriate number of days
    cover_range = {
        FacilityType.PHC: (22, 45),
        FacilityType.CHC: (28, 55),
        FacilityType.WAREHOUSE: (40, 75),
    }[fac.type]
    total = _round_to_pack(daily * rng.uniform(*cover_range), pack)
    n_batches = rng.randint(2, 4) if fac.type is FacilityType.WAREHOUSE else rng.randint(1, 3)
    n_batches = max(1, min(n_batches, total // pack))
    cuts = sorted(rng.sample(range(1, total // pack), n_batches - 1)) if n_batches > 1 else []
    bounds = [0, *cuts, total // pack]
    lag = {FacilityType.PHC: rng.randint(0, 2), FacilityType.CHC: rng.randint(0, 1)}.get(
        fac.type, 0
    )
    code = med.id.removeprefix("med-").upper()[:16]
    for k in range(n_batches):
        qty = (bounds[k + 1] - bounds[k]) * pack
        stock.append(
            StockBatch(
                facility_id=fac.id,
                medicine_id=med.id,
                batch_no=f"{code}-{k + 1:02d}",
                quantity=qty,
                expiry=today + timedelta(days=rng.randint(120, 700)),
                provenance=provenance(now, lag),
            )
        )

    # --- one historical, fully received replenishment order
    ordered = rng.randint(30, 60)
    expected = ordered - rng.randint(10, 20)
    qty = _round_to_pack(daily * 30, pack)
    procurement.append(
        ProcurementRecord(
            order_id="pending",
            medicine_id=med.id,
            to_node_id=fac.id,
            from_node_id=fac.parent_id,
            qty_ordered=qty,
            qty_received=qty,
            ordered_at=now - timedelta(days=ordered),
            expected_at=now - timedelta(days=expected),
            received_at=now - timedelta(days=expected - rng.randint(-1, 2)),
            status=OrderStatus.RECEIVED,
            provenance=provenance(now, 0),
        )
    )
