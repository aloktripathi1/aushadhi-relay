"""A synthetic district-year: shortages that emerge from how a district behaves (D-059).

Two layers, kept apart on purpose:

* the **physical** layer is what happened on the shelves (stock, dispensing, unmet demand,
  receipts, write-offs). It is the ground truth.
* the **reported** layer is what the system gets to see (late and missing reports, count errors,
  unrecorded receipts, field notes). Snapshots are built from it.

Everything is SYNTHETIC. Randomness comes only from `random.Random` seeded from the config, and
"now" is injected, so the same config always gives the same year (D-001, D-007).
"""

from __future__ import annotations

import math
import random
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta

from aushadhi_relay.domain import (
    ConsumptionRecord,
    Facility,
    FacilityType,
    FieldNote,
    Medicine,
    OrderStatus,
    ProcurementRecord,
    Provenance,
    ProvenanceKind,
    RootCause,
    StockBatch,
)
from aushadhi_relay.synth.catalog import CATALOG, MedicineSpec
from aushadhi_relay.synth.world import (
    SOURCE,
    World,
    WorldConfig,
    _build_facilities,
    _round_to_pack,
    provenance,
    weekly_consumption,
)

WAREHOUSE = FacilityType.WAREHOUSE
HISTORY_WEEKS = 12

# Weekly review: order up to TARGET days of the node's own recent use when the stock position
# (on hand plus inbound) falls below REORDER days.
REORDER_DAYS = {FacilityType.PHC: 14.0, FacilityType.CHC: 18.0, WAREHOUSE: 35.0}
TARGET_DAYS = {FacilityType.PHC: 30.0, FacilityType.CHC: 40.0, WAREHOUSE: 60.0}
LEAD_DAYS = {FacilityType.PHC: (2, 6), FacilityType.CHC: (3, 8), WAREHOUSE: (18, 30)}
PARENT_RESERVE_DAYS = 7.0  # a parent keeps this many days of its own use when it fills an order
BACKORDER_DAYS = 45  # an unfilled indent stays pending this long, then it is dropped
BIG = 10**6

SHORT_COVER_DAYS = 3.0  # a leaf node is short when its physical cover falls below this
RECOVERED_COVER_DAYS = 10.0

# What each medicine does through the year: (group, peak day of year, width in days, amplitude).
_SEASON: dict[str, tuple[str, int, float, float]] = {
    "ors-sachet": ("diarrhoeal", 225, 35, 1.6),
    "zinc-20": ("diarrhoeal", 225, 35, 1.6),
    "metronidazole-400": ("diarrhoeal", 225, 40, 0.8),
    "cotrimoxazole-480": ("diarrhoeal", 225, 45, 0.5),
    "paracetamol-500": ("fever", 240, 45, 0.8),
    "paracetamol-syrup": ("fever", 240, 45, 0.8),
    "amoxicillin-500": ("fever", 240, 50, 0.4),
    "amoxicillin-syrup": ("fever", 240, 50, 0.4),
    "azithromycin-500": ("fever", 240, 50, 0.4),
    "ciprofloxacin-500": ("diarrhoeal", 225, 45, 0.4),
    "salbutamol-inhaler": ("respiratory", 15, 40, 0.9),
    "salbutamol-4": ("respiratory", 15, 40, 0.9),
    "cetirizine-10": ("respiratory", 15, 40, 0.7),
    "asv-polyvalent": ("snakebite", 220, 30, 1.2),
    "antirabies-vaccine": ("snakebite", 200, 60, 0.3),
}
OUTBREAK_GROUPS = ("diarrhoeal", "fever", "respiratory")


def _slug(medicine_id: str) -> str:
    return medicine_id.removeprefix("med-")


def season_factor(medicine_id: str, doy: int) -> float:
    """Seasonal demand multiplier for a medicine on a day of the year (1.0 = flat)."""
    spec = _SEASON.get(_slug(medicine_id))
    if spec is None:
        return 1.0
    _, peak, width, amp = spec
    d = abs(doy - peak)
    d = min(d, 365 - d)
    return 1.0 + amp * math.exp(-0.5 * (d / width) ** 2)


def medicine_group(medicine_id: str) -> str | None:
    spec = _SEASON.get(_slug(medicine_id))
    return spec[0] if spec else None


# ---------------------------------------------------------------------------- configuration


@dataclass(frozen=True)
class YearConfig:
    seed: int = 7
    days: int = 364
    warmup_days: int = 84  # simulated before `start` so the first snapshot has 12 weeks of history
    start: date = date(2026, 1, 5)  # a Monday: reviews and snapshots fall on Mondays
    n_outbreaks: int = 12
    n_supplier_delays: int = 14
    district: str = "sampleganj"  # fictional
    report_miss: float = 0.06  # chance a PHC misses a weekly report (the reading goes stale)
    record_fault: float = 0.012  # chance a reading is wrong because a receipt was never entered
    gross_error: float = 0.004  # chance of a x10 or /10 counting or unit mistake


# ---------------------------------------------------------------------------- events


@dataclass(frozen=True)
class Outbreak:
    block: str  # a CHC id: the CHC and its PHCs
    group: str
    start: int  # day index relative to `start`
    days: int
    multiplier: float


@dataclass(frozen=True)
class SupplierDelay:
    medicine_id: str
    start: int
    days: int  # supplier orders placed in this window are affected
    extra_lead: int
    fill_rate: float


@dataclass(frozen=True)
class Episode:
    """A physical shortage at a patient-facing node, with the cause the process recorded."""

    facility_id: str
    medicine_id: str
    start: date
    end: date
    unmet_units: int
    min_cover_days: float
    cause: RootCause
    effects: tuple[tuple[RootCause, int], ...]  # every driver present, with its size in units
    solvable_by_transfer: bool  # was there stock elsewhere in the district above its own need?
    stockout: bool  # patients were turned away (a material amount); otherwise a near-miss


@dataclass(frozen=True)
class RecordFault:
    """A reading that said 'short' while the shelf was not (a data problem, not a shortage)."""

    day: date
    facility_id: str
    medicine_id: str
    reported_qty: int
    physical_qty: int


# ---------------------------------------------------------------------------- state


@dataclass
class _Batch:
    batch_no: str
    qty: int
    expiry: date


@dataclass
class _Order:
    order_id: str
    medicine_id: str
    to_id: str
    from_id: str | None
    qty_ordered: int
    qty_filled: int
    ordered: int
    expected: int
    arrive: int
    batches: list[_Batch]
    arrived: bool = False
    pending: int = 0  # backordered at the parent, still to ship
    short: int = 0  # how much of the indent the parent could not fill when it was placed
    settled: int = 10**6  # the day the backorder was shipped in full or dropped

    @property
    def late_days(self) -> int:
        return max(0, self.arrive - self.expected)


@dataclass
class _Pair:
    facility: Facility
    spec: MedicineSpec
    size: float
    batches: list[_Batch] = field(default_factory=list)
    dispensed: list[int] = field(default_factory=list)  # to patients, per day
    shipped: list[int] = field(default_factory=list)  # to child nodes, per day
    unmet: list[int] = field(default_factory=list)
    end_qty: list[int] = field(default_factory=list)
    batch_hist: deque[tuple[tuple[str, int, date], ...]] = field(
        default_factory=lambda: deque(maxlen=12)
    )
    expired_units: int = 0
    received_units: int = 0
    initial_units: int = 0

    def on_hand(self) -> int:
        return sum(b.qty for b in self.batches)


def o_fac_type(pair: _Pair) -> FacilityType:
    return pair.facility.type


def _take(batches: list[_Batch], qty: int) -> list[_Batch]:
    """Remove `qty` units, earliest expiry first. Returns what was taken."""
    batches.sort(key=lambda b: b.expiry)
    taken: list[_Batch] = []
    need = qty
    for b in batches:
        if need <= 0:
            break
        n = min(b.qty, need)
        if n:
            taken.append(_Batch(b.batch_no, n, b.expiry))
            b.qty -= n
            need -= n
    batches[:] = [b for b in batches if b.qty > 0]
    return taken


def _merge(batches: list[_Batch], incoming: list[_Batch]) -> None:
    for inc in incoming:
        for b in batches:
            if b.batch_no == inc.batch_no and b.expiry == inc.expiry:
                b.qty += inc.qty
                break
        else:
            batches.append(_Batch(inc.batch_no, inc.qty, inc.expiry))


# ---------------------------------------------------------------------------- result


@dataclass(frozen=True)
class YearRun:
    config: YearConfig
    facilities: tuple[Facility, ...]
    medicines: tuple[Medicine, ...]
    snapshots: dict[date, World]  # the reported state each Monday, keyed by date
    episodes: tuple[Episode, ...]
    record_faults: tuple[RecordFault, ...]
    outbreaks: tuple[Outbreak, ...]
    supplier_delays: tuple[SupplierDelay, ...]
    _pairs: dict[tuple[str, str], _Pair]
    _origin: date
    conservation: dict[str, int]

    def _idx(self, day: date) -> int:
        return (day - self._origin).days

    def physical_qty(self, facility_id: str, medicine_id: str, day: date) -> int:
        """Units physically on the shelf at the end of `day`."""
        pair = self._pairs.get((facility_id, medicine_id))
        if pair is None:
            return 0
        return pair.end_qty[self._idx(day)]

    def true_daily_use(
        self, facility_id: str, medicine_id: str, day: date, window: int = 14
    ) -> float:
        """What the node actually moved per day over the `window` days ending at `day`."""
        pair = self._pairs.get((facility_id, medicine_id))
        if pair is None:
            return 0.0
        i = self._idx(day)
        lo = max(0, i - window + 1)
        span = pair.dispensed[lo : i + 1]
        return sum(span) / max(1, len(span))

    def unmet_between(self, facility_id: str, medicine_id: str, lo: date, hi: date) -> int:
        pair = self._pairs.get((facility_id, medicine_id))
        if pair is None:
            return 0
        return sum(pair.unmet[self._idx(lo) : self._idx(hi) + 1])


# ---------------------------------------------------------------------------- simulation

_AUTHORS = ("ANM Sunita", "Pharmacist R. Yadav", "Store-in-charge", "MO PHC", "Lab tech Anil")
_EN_OUTBREAK = (
    "More patients than usual with loose motions and fever this week, stock going fast.",
    "OPD has doubled since Monday. Many children with diarrhoea from two villages.",
    "Cases are up in the block, we are dispensing more than the register expects.",
    "Heavy OPD this week, seasonal fever, using stock faster than planned.",
)
_HI_OUTBREAK = (
    "Is hafte dast aur bukhar ke mareez bahut zyada aaye, dawa jaldi khatam ho rahi hai.",
    "Gaon mein bimari phail rahi hai, OPD double ho gaya, stock kam pad raha hai.",
    "Block mein cases badh gaye hain, register se zyada dawa lag rahi hai.",
)
_EN_LATE = (
    "Indent was placed last week but the supply has not reached us yet.",
    "Waiting for the last order, the store said the truck is delayed.",
    "Supply late again, no date given by the CHC store.",
)
_HI_LATE = (
    "Pichhle hafte ka indent diya tha, maal abhi tak nahi aaya.",
    "Gaadi late hai, store ne kaha agle hafte aayega.",
    "Supply mein deri, CHC store se koi tarikh nahi mili.",
)
_EN_RECORD = (
    "Stock register not updated after the last delivery, entry pending.",
    "Count may be wrong, new stock came but I have not entered it yet.",
)
_HI_RECORD = (
    "Naya maal aaya tha par register mein entry baaki hai.",
    "Gintee galat ho sakti hai, delivery ki entry abhi nahi hui.",
)
_NOISE = (
    "Cold-chain fridge serviced today, no issue.",
    "Staff meeting on Thursday about the vaccination drive.",
    "New ANM joined this week.",
    "Electricity was off for two days, generator used.",
    "Monthly report sent to the block office.",
    "Roof repair work in the store room, stock moved to the corridor.",
)


class _Sim:
    def __init__(self, cfg: YearConfig) -> None:
        self.cfg = cfg
        self.rng = random.Random(cfg.seed)
        wc = WorldConfig(seed=cfg.seed, district=cfg.district)
        self.facilities = _build_facilities(wc, self.rng)
        self.medicines = tuple(s.medicine for s in CATALOG)
        self.origin = cfg.start - timedelta(days=cfg.warmup_days)
        self.total_days = cfg.warmup_days + cfg.days
        self.pairs: dict[tuple[str, str], _Pair] = {}
        self.orders: list[_Order] = []
        self.open_orders: dict[tuple[str, str], list[_Order]] = {}
        self.orders_by_pair: dict[tuple[str, str], list[_Order]] = {}
        self.due: dict[int, list[_Order]] = {}
        self.backlog: dict[tuple[str, str], list[_Order]] = {}
        self.batch_seq: dict[str, int] = {}
        self.order_seq = 0
        self.supplier_received = 0
        self.record_faults: list[RecordFault] = []
        self.snapshots: dict[date, World] = {}
        self._build_pairs()
        self.outbreaks = self._plan_outbreaks()
        self.delays = self._plan_delays()

    # ------------------------------------------------------------------ setup
    def _build_pairs(self) -> None:
        rng = self.rng
        size = {
            f.id: min(3.0, max(0.35, math.exp(rng.gauss(0.0, 0.45))))
            for f in self.facilities
            if f.type is not WAREHOUSE
        }
        leaf_use: dict[str, float] = {}
        for spec in CATALOG:
            for fac in self.facilities:
                if fac.type is WAREHOUSE:
                    continue
                base = spec.daily_use_phc if fac.type is FacilityType.PHC else spec.daily_use_chc
                if fac.type not in spec.medicine.edl_tiers or base <= 0:
                    continue
                pair = _Pair(fac, spec, size[fac.id])
                self.pairs[(fac.id, spec.medicine.id)] = pair
                leaf_use[spec.medicine.id] = (
                    leaf_use.get(spec.medicine.id, 0.0) + base * size[fac.id]
                )
        wh = next(f for f in self.facilities if f.type is WAREHOUSE)
        for spec in CATALOG:
            if leaf_use.get(spec.medicine.id, 0) > 0:
                self.pairs[(wh.id, spec.medicine.id)] = _Pair(wh, spec, 1.0)
        for (_fid, mid), pair in self.pairs.items():
            daily = leaf_use[mid] if pair.facility.type is WAREHOUSE else self._base_use(pair)
            cover = {FacilityType.PHC: (18, 40), FacilityType.CHC: (22, 50), WAREHOUSE: (35, 70)}[
                pair.facility.type
            ]
            qty = _round_to_pack(daily * rng.uniform(*cover), pair.spec.medicine.pack_size)
            n = rng.randint(1, 3)
            per = max(pair.spec.medicine.pack_size, qty // n)
            for _ in range(n):
                pair.batches.append(
                    _Batch(
                        self._batch_no(mid),
                        per,
                        self.origin + timedelta(days=rng.randint(200, 700)),
                    )
                )
            pair.initial_units = pair.on_hand()

    def _base_use(self, pair: _Pair) -> float:
        s = pair.spec
        base = s.daily_use_phc if pair.facility.type is FacilityType.PHC else s.daily_use_chc
        return base * pair.size

    def _batch_no(self, medicine_id: str) -> str:
        n = self.batch_seq.get(medicine_id, 0) + 1
        self.batch_seq[medicine_id] = n
        return f"{_slug(medicine_id).upper()[:14]}-{n:04d}"

    def _plan_outbreaks(self) -> tuple[Outbreak, ...]:
        chcs = [f.id for f in self.facilities if f.type is FacilityType.CHC]
        out = []
        for _ in range(self.cfg.n_outbreaks):
            group = self.rng.choice(OUTBREAK_GROUPS)
            out.append(
                Outbreak(
                    block=self.rng.choice(chcs),
                    group=group,
                    start=self.rng.randint(-self.cfg.warmup_days // 2, self.cfg.days - 20),
                    days=self.rng.randint(14, 35),
                    multiplier=round(self.rng.uniform(1.8, 3.5), 2),
                )
            )
        return tuple(sorted(out, key=lambda o: o.start))

    def _plan_delays(self) -> tuple[SupplierDelay, ...]:
        meds = [s.medicine.id for s in CATALOG]
        out = []
        for _ in range(self.cfg.n_supplier_delays):
            out.append(
                SupplierDelay(
                    medicine_id=self.rng.choice(meds),
                    start=self.rng.randint(-self.cfg.warmup_days // 2, self.cfg.days - 30),
                    days=self.rng.randint(14, 28),
                    extra_lead=self.rng.randint(14, 42),
                    fill_rate=round(self.rng.uniform(0.35, 0.9), 2),
                )
            )
        return tuple(sorted(out, key=lambda d: d.start))

    # ------------------------------------------------------------------ helpers
    def _block_of(self, fac: Facility) -> str | None:
        if fac.type is FacilityType.CHC:
            return fac.id
        return fac.parent_id if fac.type is FacilityType.PHC else None

    def outbreak_multiplier(self, fac: Facility, medicine_id: str, day: int) -> float:
        group = medicine_group(medicine_id)
        block = self._block_of(fac)
        mult = 1.0
        for o in self.outbreaks:
            if o.group == group and o.block == block and o.start <= day < o.start + o.days:
                mult = max(mult, o.multiplier)
        return mult

    def _est_use(self, pair: _Pair, i: int) -> float:
        lo = max(0, i - 28)
        n = i - lo
        if n < 7:
            return max(0.05, self._base_use(pair))
        moved = sum(pair.dispensed[lo:i]) + sum(pair.shipped[lo:i])
        return max(0.05, moved / n)

    def _inbound(self, to_id: str, medicine_id: str) -> int:
        key = (to_id, medicine_id)
        moving = sum(o.qty_filled for o in self.open_orders.get(key, ()))
        waiting = sum(o.pending for o in self.orders_by_pair.get(key, ()) if o.pending > 0)
        return moving + waiting

    def _record(self, o: _Order) -> None:
        key = (o.to_id, o.medicine_id)
        self.orders.append(o)
        self.open_orders.setdefault(key, []).append(o)
        self.orders_by_pair.setdefault(key, []).append(o)
        self.due.setdefault(o.arrive, []).append(o)

    # ------------------------------------------------------------------ the day loop
    def run(self) -> None:
        by_node: dict[str, list[_Pair]] = {}
        for (fid, _), pair in self.pairs.items():
            by_node.setdefault(fid, []).append(pair)
        for i in range(self.total_days):
            today = self.origin + timedelta(days=i)
            self._arrivals(i)
            self._expire(today)
            self._demand(today, i)
            if today.weekday() == 0:
                self._review(i, today)
            for pair in self.pairs.values():
                pair.end_qty.append(pair.on_hand())
                pair.batch_hist.append(tuple((b.batch_no, b.qty, b.expiry) for b in pair.batches))
            if today >= self.cfg.start and today.weekday() == 0:
                self.snapshots[today] = self._snapshot(i, today)

    def _arrivals(self, i: int) -> None:
        for o in self.due.pop(i, ()):
            pair = self.pairs[(o.to_id, o.medicine_id)]
            _merge(pair.batches, o.batches)
            pair.received_units += o.qty_filled
            o.arrived = True
            self.open_orders[(o.to_id, o.medicine_id)].remove(o)
            if o.from_id is None:
                self.supplier_received += o.qty_filled
            self._drain(pair, i)

    def _expire(self, today: date) -> None:
        for pair in self.pairs.values():
            dead = [b for b in pair.batches if b.expiry <= today]
            if dead:
                pair.expired_units += sum(b.qty for b in dead)
                pair.batches = [b for b in pair.batches if b.expiry > today]

    def _demand(self, today: date, i: int) -> None:
        rng = self.rng
        doy = today.timetuple().tm_yday
        dow = (1.12, 1.05, 1.0, 0.98, 1.0, 0.95, 0.5)[today.weekday()]
        for pair in self.pairs.values():
            pair.shipped.append(0)  # shipments are added when a child's order is filled
            if pair.facility.type is WAREHOUSE:
                pair.dispensed.append(0)
                pair.unmet.append(0)
                continue
            mid = pair.spec.medicine.id
            mean = (
                self._base_use(pair)
                * season_factor(mid, doy)
                * dow
                * self.outbreak_multiplier(pair.facility, mid, i - self.cfg.warmup_days)
            )
            want = max(0, round(rng.gauss(mean, math.sqrt(mean) * 0.9 + 0.05 * mean)))
            have = pair.on_hand()
            given = min(want, have)
            _take(pair.batches, given)
            pair.dispensed.append(given)
            pair.unmet.append(want - given)

    def _drain(self, parent: _Pair, i: int) -> None:
        """Ship backordered indents, oldest first, once the parent has stock above its reserve."""
        med = parent.spec.medicine
        for o in self.backlog.get((parent.facility.id, med.id), [])[:]:
            if i - o.ordered > BACKORDER_DAYS:
                o.pending = 0
                o.settled = i
                self.backlog[(parent.facility.id, med.id)].remove(o)
                continue
            reserve = PARENT_RESERVE_DAYS * self._est_use(parent, i)
            room = int(max(0, parent.on_hand() - reserve))
            give = min(o.pending, (room // med.pack_size) * med.pack_size)
            if give <= 0:
                continue
            lo, hi = LEAD_DAYS[o_fac_type(self.pairs[(o.to_id, med.id)])]
            lead = self.rng.randint(lo, hi)
            batches = _take(parent.batches, give)
            parent.shipped[-1] += give
            o.pending -= give
            self.order_seq += 1
            self._record(
                _Order(
                    f"ord-{self.order_seq:06d}",
                    med.id,
                    o.to_id,
                    parent.facility.id,
                    give,
                    give,
                    o.ordered,
                    i + lead,
                    i + lead,
                    batches,
                )
            )
            if o.pending < med.pack_size:
                o.pending = 0
                o.settled = i
                self.backlog[(parent.facility.id, med.id)].remove(o)

    def _review(self, i: int, today: date) -> None:
        for parent in self.pairs.values():
            if self.backlog.get((parent.facility.id, parent.spec.medicine.id)):
                self._drain(parent, i)
        order = {FacilityType.PHC: 0, FacilityType.CHC: 1, WAREHOUSE: 2}
        for pair in sorted(self.pairs.values(), key=lambda p: order[p.facility.type]):
            fac, med = pair.facility, pair.spec.medicine
            use = self._est_use(pair, i)
            position = pair.on_hand() + self._inbound(fac.id, med.id)
            if position >= REORDER_DAYS[fac.type] * use:
                continue
            want = _round_to_pack(TARGET_DAYS[fac.type] * use - position, med.pack_size)
            if want <= 0:
                continue
            self._place(pair, want, i, today)

    def _place(self, pair: _Pair, qty: int, i: int, today: date) -> None:
        fac, med = pair.facility, pair.spec.medicine
        lo, hi = LEAD_DAYS[fac.type]
        nominal = self.rng.randint(lo, hi)
        self.order_seq += 1
        oid = f"ord-{self.order_seq:06d}"
        if fac.type is WAREHOUSE:
            extra, fill = 0, 1.0
            for d in self.delays:
                if (
                    d.medicine_id == med.id
                    and d.start <= i - self.cfg.warmup_days < d.start + d.days
                ):
                    extra, fill = max(extra, d.extra_lead), min(fill, d.fill_rate)
            got = max(med.pack_size, _round_to_pack(qty * fill, med.pack_size))
            shelf = (
                self.rng.randint(45, 120)
                if self.rng.random() < 0.12
                else self.rng.randint(240, 730)
            )
            batch = _Batch(
                self._batch_no(med.id), got, today + timedelta(days=extra + nominal + shelf)
            )
            self._record(
                _Order(
                    oid,
                    med.id,
                    fac.id,
                    None,
                    qty,
                    got,
                    i,
                    i + nominal,
                    i + nominal + extra,
                    [batch],
                )
            )
            return
        parent = self.pairs.get((fac.parent_id or "", med.id))
        if parent is None:
            return
        reserve = PARENT_RESERVE_DAYS * self._est_use(parent, i)
        give = int(max(0, parent.on_hand() - reserve))
        give = min(qty, (give // med.pack_size) * med.pack_size)
        batches = _take(parent.batches, give) if give > 0 else []
        # a parent's "dispensed" is what it shipped: that is the use its own reorders follow
        parent.shipped[-1] += give
        order = _Order(
            oid, med.id, fac.id, parent.facility.id, qty, give, i, i + nominal, i + nominal, batches
        )
        rest = qty - give
        if rest >= med.pack_size:
            order.pending = order.short = rest
            self.backlog.setdefault((parent.facility.id, med.id), []).append(order)
        self._record(order)

    # ------------------------------------------------------------------ the reported layer
    def _snapshot(self, i: int, today: date) -> World:
        rng = random.Random(f"{self.cfg.seed}-snap-{today.isoformat()}")
        now = datetime.combine(today, time(8, 0), tzinfo=UTC)
        stock: list[StockBatch] = []
        consumption: list[ConsumptionRecord] = []
        for (fid, mid), pair in self.pairs.items():
            fac = pair.facility
            lag = self._report_lag(fac, rng)
            hist = pair.batch_hist
            idx = len(hist) - 1 - min(lag, len(hist) - 1)
            snap = list(hist[idx]) if hist else []
            factor, fault = self._reading_error(rng)
            if fault:
                self.record_faults.append(
                    RecordFault(
                        today,
                        fid,
                        mid,
                        sum(int(q * factor) for _, q, _ in snap),
                        pair.end_qty[i],
                    )
                )
            batches = [
                StockBatch(
                    facility_id=fid,
                    medicine_id=mid,
                    batch_no=no,
                    quantity=max(0, int(q * factor)),
                    expiry=exp,
                    provenance=provenance(now, lag),
                )
                for no, q, exp in snap
            ]
            if not batches:
                batches = [
                    StockBatch(
                        facility_id=fid,
                        medicine_id=mid,
                        batch_no=f"{_slug(mid).upper()[:14]}-EMPTY",
                        quantity=0,
                        expiry=today + timedelta(days=365),
                        provenance=provenance(now, lag),
                    )
                ]
            stock.extend(batches)
            weekly = self._weekly_reported(pair, i, rng)
            consumption.extend(weekly_consumption(now, fid, mid, weekly))
        return World(
            now=now,
            facilities=self.facilities,
            medicines=self.medicines,
            stock=tuple(stock),
            consumption=tuple(consumption),
            procurement=self._orders_at(i, now),
            notes=self._notes_at(i, now, rng),
        )

    def _report_lag(self, fac: Facility, rng: random.Random) -> int:
        if fac.type is WAREHOUSE:
            return 0
        if fac.type is FacilityType.CHC:
            return rng.randint(0, 1) + (7 if rng.random() < 0.02 else 0)
        lag = rng.randint(0, 2)
        if rng.random() < self.cfg.report_miss:
            lag += rng.choice((7, 14))  # a missed weekly report: the reading is a week or two old
        return min(lag, 10)  # the history buffer is 12 days; older is capped, not invented

    def _reading_error(self, rng: random.Random) -> tuple[float, bool]:
        r = rng.random()
        if r < self.cfg.record_fault:
            return rng.uniform(0.05, 0.35), True  # a delivery nobody entered, or a miscount
        if r < self.cfg.record_fault + self.cfg.gross_error:
            return rng.choice((10.0, 0.1)), False
        return max(0.8, rng.gauss(1.0, 0.03)), False

    def _weekly_reported(self, pair: _Pair, i: int, rng: random.Random) -> list[int]:
        out: list[int] = []
        for w in range(HISTORY_WEEKS, 0, -1):
            hi = i - 7 * (w - 1)  # the newest week ends yesterday (index i-1)
            span = pair.dispensed[max(0, hi - 7) : max(0, hi)]
            qty = sum(span)
            if rng.random() < 0.03:
                qty = 0  # a missing weekly return is reported as nothing dispensed
            out.append(qty)
        return out

    def _orders_at(self, i: int, now: datetime) -> tuple[ProcurementRecord, ...]:
        out: list[ProcurementRecord] = []
        for o in self.orders:
            if o.ordered > i or i - o.arrive > 60:
                continue
            ordered_at = now - timedelta(days=i - o.ordered)
            expected_at = now - timedelta(days=i - o.expected)
            arrived = o.arrive <= i and o.arrived
            if o.qty_filled == 0 and o.short > 0 and o.settled > i:
                status, got, received_at = OrderStatus.OPEN, 0, None  # still backordered
            elif o.qty_filled == 0:
                status, got, received_at = OrderStatus.CANCELLED, 0, None
            elif arrived:
                status = (
                    OrderStatus.RECEIVED
                    if o.qty_filled >= o.qty_ordered
                    else OrderStatus.PARTIALLY_RECEIVED
                )
                got, received_at = o.qty_filled, now - timedelta(days=i - o.arrive)
            else:
                status, got, received_at = OrderStatus.OPEN, 0, None
            out.append(
                ProcurementRecord(
                    order_id=o.order_id,
                    medicine_id=o.medicine_id,
                    to_node_id=o.to_id,
                    from_node_id=o.from_id,
                    qty_ordered=max(1, o.qty_ordered),
                    qty_received=got,
                    ordered_at=ordered_at,
                    expected_at=expected_at,
                    received_at=received_at,
                    status=status,
                    provenance=provenance(now, 0),
                )
            )
        return tuple(out)

    def _notes_at(self, i: int, now: datetime, rng: random.Random) -> tuple[FieldNote, ...]:
        notes: list[FieldNote] = []
        seq = 0

        def add(fid: str, mid: str | None, text: str, age: int) -> None:
            nonlocal seq
            seq += 1
            when = now - timedelta(days=age, hours=rng.randint(0, 8))
            notes.append(
                FieldNote(
                    note_id=f"note-{now:%Y%m%d}-{seq:04d}",
                    facility_id=fid,
                    medicine_id=mid,
                    written_at=when,
                    author=rng.choice(_AUTHORS),
                    text=text,
                    provenance=Provenance(
                        source=SOURCE,
                        kind=ProvenanceKind.SYNTHETIC,
                        as_of=when,
                        confidence=0.6,
                    ),
                )
            )

        day = i - self.cfg.warmup_days
        for o in self.outbreaks:
            if o.start <= day < o.start + o.days:
                for fac in self.facilities:
                    if self._block_of(fac) == o.block and rng.random() < 0.35:
                        meds = [
                            s.medicine.id
                            for s in CATALOG
                            if medicine_group(s.medicine.id) == o.group
                        ]
                        text = rng.choice(_EN_OUTBREAK if rng.random() < 0.55 else _HI_OUTBREAK)
                        add(fac.id, rng.choice(meds), text, rng.randint(0, 6))
        for ord_ in self.orders:
            waiting = ord_.short > 0 and ord_.expected <= i < ord_.settled
            if waiting and rng.random() < 0.4:
                text = rng.choice(_EN_LATE if rng.random() < 0.55 else _HI_LATE)
                add(ord_.to_id, ord_.medicine_id, text, rng.randint(0, 5))
        for f in self.record_faults:
            if f.day == now.date() and rng.random() < 0.35:
                text = rng.choice(_EN_RECORD if rng.random() < 0.55 else _HI_RECORD)
                add(f.facility_id, f.medicine_id, text, rng.randint(0, 3))
        for fac in self.facilities:
            if rng.random() < 0.04:
                add(fac.id, None, rng.choice(_NOISE), rng.randint(0, 9))
        return tuple(notes)

    # ------------------------------------------------------------------ ground truth
    def episodes(self) -> tuple[Episode, ...]:
        out: list[Episode] = []
        warm = self.cfg.warmup_days
        for pair in self.pairs.values():
            if pair.facility.type is WAREHOUSE:
                continue
            n = len(pair.end_qty)
            start: int | None = None
            calm = 0
            unmet = 0
            worst = 99.0
            for i in range(warm, n):
                use = max(0.05, sum(pair.dispensed[max(0, i - 13) : i + 1]) / min(14, i + 1))
                cover = pair.end_qty[i] / use
                short = pair.unmet[i] > 0 or cover < SHORT_COVER_DAYS
                if start is None:
                    if short:
                        start, calm, unmet, worst = i, 0, pair.unmet[i], cover
                    continue
                unmet += pair.unmet[i]
                worst = min(worst, cover)
                if not short and cover > RECOVERED_COVER_DAYS and pair.unmet[i] == 0:
                    calm += 1
                else:
                    calm = 0
                if calm >= 5:
                    out.append(self._episode(pair, start, i - 5, unmet, worst))
                    start = None
            if start is not None:
                out.append(self._episode(pair, start, n - 1, unmet, worst))
        return tuple(sorted(out, key=lambda e: (e.start, e.facility_id, e.medicine_id)))

    def _episode(self, pair: _Pair, s: int, e: int, unmet: int, worst: float) -> Episode:
        fac, mid = pair.facility, pair.spec.medicine.id
        use = max(0.05, self._est_use(pair, s))
        lookback = range(max(0, s - 28), s + 1)
        # outbreak: extra units dispensed or wanted above the node's normal for the days it was on
        extra = 0.0
        for d in lookback:
            m = self.outbreak_multiplier(fac, mid, d - self.cfg.warmup_days)
            if m > 1.0:
                extra += (m - 1.0) * self._base_use(pair)
        # late orders that were meant to land in the 28 days before the episode
        late = 0.0
        for o in self.orders_by_pair.get((fac.id, mid), ()):
            if o.short > 0 and o.expected <= s and o.settled >= s - 28:
                late += min(max(0, min(o.settled, s) - o.expected), 28) * use
        parent = self.pairs.get((fac.parent_id or "", mid))
        elsewhere = 0
        if parent is not None:
            elsewhere = parent.end_qty[min(s, len(parent.end_qty) - 1)]
        sibs = [
            p
            for (f, m), p in self.pairs.items()
            if m == mid and f != fac.id and p.facility.type is not WAREHOUSE
        ]
        spare = sum(
            max(0, p.end_qty[s] - int(14 * max(0.05, self._est_use(p, s)))) for p in sibs
        ) + (
            max(0, elsewhere - int(PARENT_RESERVE_DAYS * self._est_use(parent, s))) if parent else 0
        )
        material = unmet >= max(5.0, 2.0 * use)
        need = max(1, int(unmet + use * 7))
        parent_excess = (
            max(0, elsewhere - int(30 * max(0.05, self._est_use(parent, s)))) if parent else 0
        )
        imbalance = float(min(parent_excess, need)) if parent_excess >= need else 0.0
        effects = {
            RootCause.DEMAND_SPIKE: int(extra),
            RootCause.DELAYED_REPLENISHMENT: int(late),
            RootCause.DISTRIBUTION_IMBALANCE: int(imbalance),
        }
        live = {c: v for c, v in effects.items() if v >= max(5.0, 0.5 * use)}
        cause = max(live, key=lambda c: live[c]) if live else RootCause.UNKNOWN
        return Episode(
            facility_id=fac.id,
            medicine_id=mid,
            start=self.origin + timedelta(days=s),
            end=self.origin + timedelta(days=e),
            unmet_units=unmet,
            min_cover_days=round(worst, 2),
            cause=cause,
            effects=tuple(sorted(live.items(), key=lambda kv: -kv[1])),
            solvable_by_transfer=spare >= need,
            stockout=material,
        )


def simulate_year(config: YearConfig | None = None) -> YearRun:
    """Run the district for a warm-up plus a year and return the reported snapshots and truth."""
    cfg = config or YearConfig()
    sim = _Sim(cfg)
    sim.run()
    on_hand = sum(p.on_hand() for p in sim.pairs.values())
    transit = sum(o.qty_filled for o in sim.orders if not o.arrived and o.from_id is not None)
    leaf_out = sum(sum(p.dispensed) for p in sim.pairs.values() if p.facility.type is not WAREHOUSE)
    return YearRun(
        config=cfg,
        facilities=sim.facilities,
        medicines=sim.medicines,
        snapshots=sim.snapshots,
        episodes=sim.episodes(),
        record_faults=tuple(sim.record_faults),
        outbreaks=sim.outbreaks,
        supplier_delays=sim.delays,
        _pairs=sim.pairs,
        _origin=sim.origin,
        conservation={
            "initial": sum(p.initial_units for p in sim.pairs.values()),
            "supplier_received": sim.supplier_received,
            "dispensed": leaf_out,
            "expired": sum(p.expired_units for p in sim.pairs.values()),
            "on_hand": on_hand,
            "in_transit": transit,
        },
    )
