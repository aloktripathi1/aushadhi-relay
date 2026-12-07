"""The hidden suite: generated boundary and edge cases, with answers from an independent oracle.

**What it is for.** The hand-written scenarios (s01 to s09, the held-out sets) were authored by
the same person who wrote the planner and the prompts, so they mostly confirm what the author
already believed. This suite is built to *find mistakes*: every case sits on a line the rules draw
(exactly 7.0 days of cover, stock exactly at the protected level, a batch expiring exactly on the
shelf-life horizon, a reading exactly one week old, a record that half-overlaps the consumption
window) or in an awkward corner (no demand data, a pack size that does not divide the stock, a
future-dated reading, a commitment that expires this very instant).

**Hidden, in the only sense that is honest here.** The code is public, so the *generator* is not
secret. What is hidden is the **seed**: every run draws a fresh master seed, so nobody (including
the author) can tune a prompt or a rule to a fixed list of cases. A failure prints its seed and
can be replayed; after fixing it, confirm on *new* seeds. `HIDDEN_SEED` pins one for debugging.

**Answers.** Never from the planner. Each case carries an `Expected` computed by
`synth.oracle` (exact arithmetic, no import of `core`). Disagreement means the planner, the oracle
or the written spec is wrong, and each of those is worth knowing.

Families are listed in `STRUCTURAL_FAMILIES`. Cases are plain data (`HiddenCase`), deterministic
in `(master_seed, family, index)`.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta

from aushadhi_relay.domain import (
    Commitment,
    ConsumptionRecord,
    Criticality,
    Facility,
    FacilityType,
    Medicine,
    OrderStatus,
    ProcurementRecord,
    Provenance,
    ProvenanceKind,
    StockBatch,
    StockStatus,
)
from aushadhi_relay.policy import Policy, load_policy
from aushadhi_relay.synth.oracle import Expected, expected_for
from aushadhi_relay.synth.world import SOURCE, World, build_baseline_world

R, C, W = "phc-01-01", "chc-01", "wh-01"  # recipient, its parent CHC, the district warehouse
C2, P2 = "chc-02", "phc-01-02"  # a second CHC and a sibling PHC, used as extra sources
BASE_NOW = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)

STRUCTURAL_FAMILIES: tuple[str, ...] = (
    "cover_boundary",  # cover exactly at, just above and just below the shortage line
    "urgency_boundary",  # cover exactly on the 3, 7 and 14 day bands
    "need_boundary",  # the units needed fall exactly on a pack boundary
    "protect_boundary",  # a source holds exactly its protected level, plus or minus one unit
    "shelf_life_boundary",  # expiry exactly on, a day before, a day after the horizon
    "freshness_boundary",  # a reading exactly one week old, plus or minus a second
    "window_edges",  # consumption records that straddle, miss or leave gaps in the window
    "pack_rounding",  # batches that are not whole packs, packs of 1, 3, 7, 12, 250
    "commitments",  # reservations that expire this instant, or never, or exceed the stock
    "batch_mix",  # quarantined, expired, superseded and future-dated readings together
    "orders_edges",  # receipts newer than the reading, overdue exactly now, cancelled orders
    "degenerate",  # no sources, no readings, no demand, all zero
    "clock_edges",  # "now" just after and just before midnight
)

_PACKS = (1, 3, 7, 10, 12, 30, 100, 250)


@dataclass(frozen=True)
class HiddenCase:
    case_id: str
    family: str
    seed: int
    index: int
    description: str
    world: World
    recipient_id: str
    medicine_id: str
    expected: Expected


# ----------------------------------------------------------------------------- record builders
def _prov(as_of: datetime) -> Provenance:
    return Provenance(source=SOURCE, kind=ProvenanceKind.SYNTHETIC, as_of=as_of, confidence=0.9)


def _batch(
    w: World,
    fid: str,
    med: str,
    no: str,
    qty: int,
    expiry_in_days: int,
    lag: timedelta = timedelta(hours=6),
    status: StockStatus = StockStatus.AVAILABLE,
) -> StockBatch:
    return StockBatch(
        facility_id=fid,
        medicine_id=med,
        batch_no=no,
        quantity=qty,
        expiry=w.now.date() + timedelta(days=expiry_in_days),
        status=status,
        provenance=_prov(w.now - lag),
    )


def _record(w: World, fid: str, med: str, first: int, last: int, qty: int) -> ConsumptionRecord:
    """Consumption over days `first..last`, counted from today (-1 is yesterday)."""
    today = w.now.date()
    end = today + timedelta(days=last)
    as_of = min(datetime.combine(end, time(23, 59), tzinfo=UTC), w.now)
    return ConsumptionRecord(
        facility_id=fid,
        medicine_id=med,
        period_start=today + timedelta(days=first),
        period_end=end,
        quantity=qty,
        provenance=_prov(as_of),
    )


def _weeks(
    w: World, fid: str, med: str, window_total: int, r: random.Random
) -> list[ConsumptionRecord]:
    """Twelve weekly records ending yesterday; the last two weeks (the window) sum to the total."""
    first = r.randint(0, window_total)
    qty = [r.randint(0, max(1, window_total)) for _ in range(10)] + [first, window_total - first]
    return [_record(w, fid, med, -7 * (12 - i), -7 * (12 - i) + 6, q) for i, q in enumerate(qty)]


@dataclass
class _Draft:
    now: datetime
    pack: int
    stock: list[StockBatch]
    consumption: list[ConsumptionRecord]
    commitments: list[Commitment]
    orders: list[ProcurementRecord]
    world: World
    med: str
    note: str = ""


_FACILITIES: tuple[Facility, ...] | None = None


def _facilities() -> tuple[Facility, ...]:
    global _FACILITIES
    if _FACILITIES is None:
        _FACILITIES = build_baseline_world().facilities
    return _FACILITIES


def _new(now: datetime, pack: int) -> _Draft:
    med = Medicine(
        id=f"med-hidden-p{pack}",
        name="Hiddenmycin",
        form="tablet",
        strength="100 mg",
        pack_size=pack,
        criticality=Criticality.STANDARD,
    )
    world = World(now=now, facilities=_facilities(), medicines=(med,))
    return _Draft(now, pack, [], [], [], [], world, med.id)


def _finish(d: _Draft, family: str, seed: int, index: int, policy: Policy) -> HiddenCase:
    world = replace(
        d.world,
        stock=tuple(d.stock),
        consumption=tuple(d.consumption),
        commitments=tuple(d.commitments),
        procurement=tuple(d.orders),
    )
    return HiddenCase(
        case_id=f"hid-{family}-{seed % 10**6:06d}-{index:03d}",
        family=family,
        seed=seed,
        index=index,
        description=d.note,
        world=world,
        recipient_id=R,
        medicine_id=d.med,
        expected=expected_for(world, R, d.med, policy),
    )


def _healthy_sources(d: _Draft, r: random.Random, extra: bool = False) -> None:
    """The parent CHC and the warehouse each hold plenty and use steadily (safe to draw from)."""
    w, m = d.world, d.med
    for fid, scale in ((C, 1), (W, 4)):
        use = r.randint(40, 120) * scale * 14
        d.consumption += _weeks(w, fid, m, use, r)
        d.stock.append(
            _batch(
                w, fid, m, f"{fid}-A", 40 * use // 14 * 3 // 2 // d.pack * d.pack + d.pack * 5, 300
            )
        )
    if extra:
        d.consumption += _weeks(w, C2, m, 700, r)
        d.stock.append(_batch(w, C2, m, "C2-A", 5000, 250))


# ----------------------------------------------------------------------------- families
def _shortage_at(d: _Draft, r: random.Random, window_total: int, usable: int) -> None:
    d.consumption += _weeks(d.world, R, d.med, window_total, r)
    if usable > 0:
        d.stock.append(_batch(d.world, R, d.med, "R-A", usable, 200))


def _cover_boundary(d: _Draft, r: random.Random, k: int, policy: Policy) -> None:
    total = 2 * r.randint(1, 300)  # even, so cover can be exactly 7.0 with a repeating decimal use
    delta = (-1, 0, 1)[k % 3]
    usable = max(0, round(policy.shortage_cover_days * total / 14) + delta)
    d.note = f"window total {total} (use {total}/14 a day), usable {usable}: cover vs 7.0 days"
    _shortage_at(d, r, total, usable)
    _healthy_sources(d, r)


def _urgency_boundary(d: _Draft, r: random.Random, k: int, policy: Policy) -> None:
    band = (policy.urgency_critical_days, policy.shortage_cover_days, policy.urgency_medium_days)[
        k % 3
    ]
    step = {3: 14, 7: 2, 14: 1}[int(band)]
    total = step * r.randint(1, 60)
    delta = (-1, 0, 1)[(k // 3) % 3]
    usable = max(0, round(band * total / 14) + delta)
    d.note = f"band {band}: window total {total}, usable {usable}"
    _shortage_at(d, r, total, usable)
    _healthy_sources(d, r)


def _need_boundary(d: _Draft, r: random.Random, k: int, policy: Policy) -> None:
    total = 7 * r.randint(1, 80)  # 30 * total / 14 is a whole number of units
    want = policy.target_cover_days * total // 14
    m = r.randint(1, 5)
    # choose usable so that (want - usable) is exactly m packs, then nudge by -1, 0, +1
    usable = max(0, want - m * d.pack + (-1, 0, 1)[k % 3])
    d.note = f"window total {total}: units wanted {want}, usable {usable}, pack {d.pack}"
    _shortage_at(d, r, total, min(usable, int(policy.shortage_cover_days * total / 14)))
    _healthy_sources(d, r)


def _protect_boundary(d: _Draft, r: random.Random, k: int, policy: Policy) -> None:
    w, m, pack = d.world, d.med, d.pack
    _shortage_at(d, r, 14 * r.randint(8, 30), r.randint(0, 20))
    total = r.randint(2, 400)  # the CHC's own window total (arbitrary, often repeating decimals)
    d.consumption += _weeks(w, C, m, total, r)
    protect = -(-total * policy.protect_days[FacilityType.CHC] // 14)  # ceil, exact in integers
    committed = r.choice((0, 0, pack, 3 * pack + 1))
    held = max(0, protect + committed + r.randint(0, 3) * pack + (-1, 0, 1)[k % 3])
    parts = r.randint(1, 3)
    cuts = sorted(r.randint(0, held) for _ in range(parts - 1))
    sizes = [b - a for a, b in zip([0, *cuts], [*cuts, held], strict=True)]
    for i, q in enumerate(sizes):
        d.stock.append(_batch(w, C, m, f"C-{i}", q, 200 + 10 * i))
    if committed:
        d.commitments.append(
            Commitment(node_id=C, medicine_id=m, quantity=committed, reason="programme", until=None)
        )
    d.consumption += _weeks(w, W, m, 14 * 400, r)
    d.stock.append(_batch(w, W, m, "W-A", 9000 // pack * pack + pack, 300))
    d.note = f"CHC window total {total}, protected {protect}, committed {committed}, holds {held}"


def _shelf_life_boundary(d: _Draft, r: random.Random, k: int, policy: Policy) -> None:
    w, m, pack = d.world, d.med, d.pack
    _shortage_at(d, r, 14 * r.randint(10, 40), r.randint(0, 30))
    d.consumption += _weeks(w, C, m, 14 * 30, r)
    horizon = policy.transit_days + policy.min_shelf_life_days
    edge = horizon + (-1, 0, 1)[k % 3]
    d.stock.append(_batch(w, C, m, "C-edge", 4000 // pack * pack + pack, edge))
    d.stock.append(_batch(w, C, m, "C-fresh", 900 // pack * pack + pack, 400))
    # the recipient holds a batch that expires today / tomorrow / yesterday
    today_edge = (-1, 0, 1)[(k // 3) % 3]
    d.stock.append(_batch(w, R, m, "R-edge", 3 * pack, today_edge))
    d.note = (
        f"source batch expires in {edge} d (line is {horizon}); recipient batch in {today_edge} d"
    )


def _freshness_boundary(d: _Draft, r: random.Random, k: int, policy: Policy) -> None:
    w, m, pack = d.world, d.med, d.pack
    week = timedelta(days=policy.freshness_days)
    lag = (
        week - timedelta(seconds=1),
        week,
        week + timedelta(microseconds=1),
        week + timedelta(seconds=1),
        week - timedelta(microseconds=1),
    )[k % 5]
    on_recipient = r.random() < 0.4
    total = 14 * r.randint(5, 30)
    d.consumption += _weeks(w, R, m, total, r)
    d.stock.append(
        _batch(
            w,
            R,
            m,
            "R-A",
            r.randint(0, total // 14 * 5),
            200,
            lag=lag if on_recipient else timedelta(hours=3),
        )
    )
    d.consumption += _weeks(w, C, m, 14 * 40, r)
    d.stock.append(
        _batch(
            w,
            C,
            m,
            "C-A",
            6000 // pack * pack + pack,
            300,
            lag=timedelta(hours=3) if on_recipient else lag,
        )
    )
    d.consumption += _weeks(w, W, m, 14 * 200, r)
    d.stock.append(_batch(w, W, m, "W-A", 20000 // pack * pack + pack, 300))
    d.note = (
        f"a reading is {lag} old (limit {week}) on the {'recipient' if on_recipient else 'source'}"
    )


def _window_edges(d: _Draft, r: random.Random, k: int, policy: Policy) -> None:
    w, m = d.world, d.med
    qty = r.randint(20, 400)
    shapes = {
        0: [(-20, -1, qty)],  # one record straddling the start of the 14-day window
        1: [(-3, -1, qty)],  # only the last three days are recorded
        2: [(-14, -1, qty), (0, 0, 9999)],  # a record dated today is outside the window
        3: [(-14, -1, 0)],  # a full window of zeros: no demand
        4: [],  # no consumption records at all
        5: [(-40, -20, qty)],  # records exist but all older than the window
        6: [(-14, -2, qty)],  # the window minus yesterday
        7: [(-30, -15, qty), (-14, -1, 3 * qty)],  # old history then the window
        8: [(-6, 0, qty)],  # a week that ends today
        9: [(-14, -8, qty), (-4, -1, qty)],  # a gap in the middle
        10: [(-14, -1, qty), (1, 7, 5000)],  # future-dated record
    }
    shape = shapes[k % len(shapes)]
    d.consumption += [_record(w, R, m, a, b, q) for a, b, q in shape]
    d.stock.append(_batch(w, R, m, "R-A", r.randint(0, 40), 200))
    _healthy_sources(d, r)
    d.note = f"consumption shape {k % len(shapes)}: {shape}"


def _pack_rounding(d: _Draft, r: random.Random, k: int, policy: Policy) -> None:
    w, m, pack = d.world, d.med, d.pack
    _shortage_at(d, r, 14 * r.randint(3, 60), r.randint(0, 20))
    for fid, scale in ((C, 30), (W, 150)):
        d.consumption += _weeks(w, fid, m, 14 * scale, r)
        for i in range(r.randint(1, 4)):
            ragged = r.randint(pack, 40 * pack) + r.randint(
                0, pack - 1
            )  # not a whole number of packs
            d.stock.append(
                _batch(
                    w,
                    fid,
                    m,
                    f"{fid}-{i}",
                    ragged + scale * 21 * (1 if i == 0 else 0),
                    150 + 20 * i,
                )
            )
    d.note = f"pack {pack}; ragged batches"


def _commitments(d: _Draft, r: random.Random, k: int, policy: Policy) -> None:
    w, m, pack = d.world, d.med, d.pack
    _shortage_at(d, r, 14 * r.randint(10, 30), r.randint(0, 10))
    d.consumption += _weeks(w, C, m, 14 * 40, r)
    d.stock.append(_batch(w, C, m, "C-A", 40 * 21 + 40 * pack + r.randint(0, 3 * pack), 300))
    untils = (
        None,
        d.now,
        d.now - timedelta(seconds=1),
        d.now + timedelta(microseconds=1),
        d.now + timedelta(days=30),
        d.now - timedelta(days=30),
    )
    for i in range(r.randint(1, 3)):
        d.commitments.append(
            Commitment(
                node_id=C,
                medicine_id=m,
                quantity=r.randint(1, 4) * pack + r.randint(0, 5),
                reason=f"reserve {i}",
                until=r.choice(untils),
            )
        )
    if k % 4 == 0:  # a reservation bigger than the whole stock
        d.commitments.append(
            Commitment(node_id=C, medicine_id=m, quantity=10**6, reason="huge", until=None)
        )
    d.consumption += _weeks(w, W, m, 14 * 300, r)
    d.stock.append(_batch(w, W, m, "W-A", 30000 // pack * pack, 300))
    d.note = f"commitments {[(c.quantity, c.until) for c in d.commitments]}"


def _batch_mix(d: _Draft, r: random.Random, k: int, policy: Policy) -> None:
    w, m, pack = d.world, d.med, d.pack
    horizon = policy.transit_days + policy.min_shelf_life_days
    _shortage_at(d, r, 14 * r.randint(10, 40), 0)
    d.stock.append(_batch(w, R, m, "R-old", 500, 120, lag=timedelta(days=2)))  # superseded below
    d.stock.append(_batch(w, R, m, "R-old", r.randint(0, 30), 120, lag=timedelta(hours=2)))
    d.stock.append(_batch(w, R, m, "R-q", 900, 120, status=StockStatus.QUARANTINED))
    d.stock.append(_batch(w, R, m, "R-exp", 70, r.choice((-3, -1, 0)), lag=timedelta(hours=2)))
    d.consumption += _weeks(w, C, m, 14 * 30, r)
    kinds = [
        "good",
        "quarantined",
        "near",
        "expired_today",
        "expired",
        "superseded",
        "future",
        "edge",
    ]
    for i in range(r.randint(2, 6)):
        kind = r.choice(kinds)
        q = r.randint(pack, 900)
        no = f"C-{i}-{kind}"
        if kind == "good":
            d.stock.append(_batch(w, C, m, no, q + 700, 250))
        elif kind == "quarantined":
            d.stock.append(_batch(w, C, m, no, q + 700, 250, status=StockStatus.QUARANTINED))
        elif kind == "near":
            d.stock.append(_batch(w, C, m, no, q + 700, r.randint(1, horizon - 1)))
        elif kind == "expired_today":
            d.stock.append(_batch(w, C, m, no, q + 700, 0))
        elif kind == "expired":
            d.stock.append(_batch(w, C, m, no, q + 700, -5))
        elif kind == "superseded":
            d.stock.append(_batch(w, C, m, no, 99999, 250, lag=timedelta(days=3)))
            d.stock.append(_batch(w, C, m, no, q + 700, 250, lag=timedelta(hours=4)))
        elif kind == "future":
            d.stock.append(_batch(w, C, m, no, q + 700, 250))
            d.stock.append(
                _batch(w, C, m, no, 777777, 250, lag=-timedelta(hours=5))
            )  # not yet taken
        else:
            d.stock.append(_batch(w, C, m, no, q + 700, horizon))
    if k % 5 == 0:  # a facility whose only reading is in the future
        d.stock.append(_batch(w, C2, m, "C2-fut", 5000, 250, lag=-timedelta(hours=1)))
    d.consumption += _weeks(w, W, m, 14 * 300, r)
    d.stock.append(_batch(w, W, m, "W-A", 30000 // pack * pack, 300))
    d.note = "mixed batches: " + ", ".join(
        sorted({b.batch_no.split("-")[-1] for b in d.stock if b.facility_id == C})
    )


def _orders_edges(d: _Draft, r: random.Random, k: int, policy: Policy) -> None:
    w, m = d.world, d.med
    now = d.now
    total = 14 * r.randint(8, 30)
    d.consumption += _weeks(w, R, m, total, r)
    reading_lag = timedelta(hours=r.choice((1, 20, 60)))
    d.stock.append(_batch(w, R, m, "R-A", r.randint(0, total // 14 * 4), 200, lag=reading_lag))
    reading_at = now - reading_lag

    def order(
        i: int, status: OrderStatus, expected: datetime, received: datetime | None, qty: int
    ) -> ProcurementRecord:
        ordered = min(now - timedelta(days=40), expected - timedelta(days=1))
        got = {OrderStatus.RECEIVED: qty, OrderStatus.PARTIALLY_RECEIVED: qty // 2}.get(status, 0)
        return ProcurementRecord(
            order_id=f"ord-{i}",
            medicine_id=m,
            to_node_id=R,
            from_node_id=C,
            qty_ordered=qty,
            qty_received=got,
            ordered_at=ordered,
            expected_at=expected,
            received_at=received,
            status=status,
            provenance=_prov(now - timedelta(hours=1)),
        )

    eps = (timedelta(0), timedelta(seconds=1), -timedelta(seconds=1), timedelta(microseconds=1))
    choice = k % 8
    e = eps[(k // 8) % len(eps)]
    if choice == 0:
        d.orders.append(
            order(1, OrderStatus.RECEIVED, now - timedelta(days=10), reading_at + e, 400)
        )
    elif choice == 1:
        d.orders.append(order(1, OrderStatus.OPEN, now + e, None, 400))
    elif choice == 2:
        d.orders.append(order(1, OrderStatus.CANCELLED, now - timedelta(days=9), None, 400))
    elif choice == 3:
        d.orders.append(
            order(1, OrderStatus.PARTIALLY_RECEIVED, now - timedelta(days=2), reading_at + e, 400)
        )
    elif choice == 4:
        d.orders.append(
            order(1, OrderStatus.PARTIALLY_RECEIVED, now + timedelta(days=2), reading_at + e, 400)
        )
    elif choice == 5:
        d.orders.append(
            order(
                1,
                OrderStatus.RECEIVED,
                now - timedelta(days=10),
                reading_at - timedelta(days=1),
                400,
            )
        )
    elif choice == 6:
        d.orders += [
            order(1, OrderStatus.OPEN, now - timedelta(days=3), None, 300),
            order(2, OrderStatus.RECEIVED, now - timedelta(days=8), reading_at + e, 200),
        ]
    else:
        d.orders.append(order(1, OrderStatus.OPEN, now - timedelta(days=1), None, 100))
    _healthy_sources(d, r)
    d.note = f"order shape {choice}, offset {e}"


def _degenerate(d: _Draft, r: random.Random, k: int, policy: Policy) -> None:
    w, m, pack = d.world, d.med, d.pack
    shape = k % 9
    total = 14 * r.randint(5, 30)
    if shape != 4:  # 4: the recipient has no readings at all
        d.stock.append(_batch(w, R, m, "R-A", r.randint(0, total // 14 * 3), 200))
    if shape != 5:  # 5: the recipient has stock but no consumption data
        d.consumption += _weeks(w, R, m, total, r)
    if shape == 0:  # nobody else holds this medicine
        pass
    elif shape == 1:  # only the warehouse
        d.consumption += _weeks(w, W, m, 14 * 300, r)
        d.stock.append(_batch(w, W, m, "W-A", 30000 // pack * pack, 300))
    elif shape == 2:  # sources hold nothing
        for fid in (C, W):
            d.consumption += _weeks(w, fid, m, 14 * 40, r)
            d.stock.append(_batch(w, fid, m, f"{fid}-Z", 0, 300))
    elif shape == 3:  # sources have stock but we know nothing of their demand
        d.stock.append(_batch(w, C, m, "C-A", 5000, 300))
        d.stock.append(_batch(w, W, m, "W-A", 20000, 300))
    elif shape == 6:  # all sources quarantined
        for fid in (C, W):
            d.consumption += _weeks(w, fid, m, 14 * 40, r)
            d.stock.append(_batch(w, fid, m, f"{fid}-Q", 8000, 300, status=StockStatus.QUARANTINED))
    elif shape == 7:  # zero demand at a source: nothing to protect
        d.consumption += _weeks(w, C, m, 0, r)
        d.stock.append(_batch(w, C, m, "C-A", 7 * pack + 1, 300))
    else:  # a huge number of units
        d.consumption += _weeks(w, C, m, 14 * 10**6, r)
        d.stock.append(_batch(w, C, m, "C-A", 10**9, 400))
    d.note = f"degenerate shape {shape}"


def _clock_edges(d: _Draft, r: random.Random, k: int, policy: Policy) -> None:
    # `now` was chosen by the caller; reuse the cover-boundary construction around it
    _cover_boundary(d, r, k, policy)
    d.note = f"now={d.now.isoformat()}; " + d.note


_BUILDERS = {
    "cover_boundary": _cover_boundary,
    "urgency_boundary": _urgency_boundary,
    "need_boundary": _need_boundary,
    "protect_boundary": _protect_boundary,
    "shelf_life_boundary": _shelf_life_boundary,
    "freshness_boundary": _freshness_boundary,
    "window_edges": _window_edges,
    "pack_rounding": _pack_rounding,
    "commitments": _commitments,
    "batch_mix": _batch_mix,
    "orders_edges": _orders_edges,
    "degenerate": _degenerate,
    "clock_edges": _clock_edges,
}
_CLOCKS = (
    time(0, 0, 0),
    time(0, 0, 1),
    time(7, 59, 59),
    time(23, 59, 59, 999999),
    time(12, 0, 0),
)


def hidden_case(
    master_seed: int, family: str, index: int, policy: Policy | None = None
) -> HiddenCase:
    """One case, a pure function of `(master_seed, family, index)`."""
    if family not in _BUILDERS:
        raise ValueError(f"unknown family {family!r}; choose from {', '.join(_BUILDERS)}")
    policy = policy or load_policy()
    r = random.Random(f"hidden:{master_seed}:{family}:{index}")
    pack = r.choice(_PACKS)
    now = BASE_NOW
    if family == "clock_edges":
        now = datetime.combine(
            date(2026, 12, 1) + timedelta(days=r.randint(0, 40)),
            _CLOCKS[index % len(_CLOCKS)],
            tzinfo=UTC,
        )
    draft = _new(now, pack)
    _BUILDERS[family](draft, r, index, policy)
    return _finish(draft, family, master_seed, index, policy)


def hidden_suite(
    master_seed: int, per_family: int = 12, families: tuple[str, ...] = STRUCTURAL_FAMILIES
) -> list[HiddenCase]:
    policy = load_policy()
    return [hidden_case(master_seed, f, i, policy) for f in families for i in range(per_family)]
