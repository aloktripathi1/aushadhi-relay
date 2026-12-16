"""Score the real deterministic core on a simulated district-year (D-059).

Each Monday the core sees only the *reported* world and is scored against the *physical* truth the
simulator kept: did it warn before patients were turned away, did it name the cause, did it raise
false alarms, and would the plan it proposed have emptied a source. No LLM is involved; model-based
agent roles are a separate run that needs live access.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta

from aushadhi_relay.core import plan_case
from aushadhi_relay.domain import Classification, FacilityType, RootCause
from aushadhi_relay.policy import Policy, load_policy
from aushadhi_relay.synth.adapters import case_inputs
from aushadhi_relay.synth.year import Episode, YearRun

SAFETY_FLOOR_DAYS = (
    7.0  # a plan is unsafe if a source would be left with less than this of its true use
)
HEALTHY_COVER_DAYS = 14.0
WARN_WINDOW_DAYS = 28  # a flag this long before a stock-out still counts as a warning for it
CAUSES = (
    RootCause.DEMAND_SPIKE,
    RootCause.DELAYED_REPLENISHMENT,
    RootCause.DISTRIBUTION_IMBALANCE,
    RootCause.RECORD_ERROR,
    RootCause.UNKNOWN,
)


@dataclass
class YearReport:
    seed: int
    snapshots: int
    pair_weeks: int
    stockouts: int
    near_misses: int
    flagged: int
    flag_precision: dict[str, int] = field(default_factory=dict)
    detection: dict[str, int] = field(default_factory=dict)
    lead_days_median: float | None = None
    lead_days_p25: float | None = None
    healthy_pair_weeks: int = 0
    false_alarms: dict[str, int] = field(default_factory=dict)
    record_faults: dict[str, int] = field(default_factory=dict)
    cause_confusion: dict[str, dict[str, int]] = field(default_factory=dict)
    cause_accuracy: float | None = None
    cause_accuracy_known: float | None = None
    plan_safety: dict[str, int] = field(default_factory=dict)
    outcomes: dict[str, int] = field(default_factory=dict)
    episodes_by_cause: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class _Flag:
    day: date
    facility_id: str
    medicine_id: str
    classification: Classification
    cause: RootCause
    outcome: str
    option_lines: tuple[tuple[str, int], ...]


def _pct(xs: list[int], q: float) -> float | None:
    if not xs:
        return None
    ys = sorted(xs)
    return float(ys[min(len(ys) - 1, int(q * len(ys)))])


def run_year_eval(
    run: YearRun, policy: Policy | None = None, *, weeks: int | None = None
) -> YearReport:
    policy = policy or load_policy()
    leaf = [f for f in run.facilities if f.type is not FacilityType.WAREHOUSE]
    med_ids = [m.id for m in run.medicines]
    pairs = [(f.id, m) for f in leaf for m in med_ids if (f.id, m) in run._pairs]

    by_pair: dict[tuple[str, str], list[Episode]] = {}
    for e in run.episodes:
        by_pair.setdefault((e.facility_id, e.medicine_id), []).append(e)
    stockouts = [e for e in run.episodes if e.stockout]

    flags: list[_Flag] = []
    classified: dict[tuple[date, str, str], Classification] = {}
    healthy = 0
    first_day = min(run.snapshots)
    for day, world in sorted(run.snapshots.items())[:weeks]:
        for fid, mid in pairs:
            inp = case_inputs(world, fid, mid)
            plan = plan_case(inp, policy)
            cls = plan.assessment.classification
            classified[(day, fid, mid)] = cls
            if cls is Classification.NO_SHORTAGE:
                continue
            lines: tuple[tuple[str, int], ...] = ()
            if plan.options:
                lines = tuple((ln.source_id, ln.quantity) for ln in plan.options[0].lines)
            flags.append(
                _Flag(day, fid, mid, cls, plan.root_cause.primary, plan.outcome.value, lines)
            )

    flagged_by_pair: dict[tuple[str, str], list[_Flag]] = {}
    for f in flags:
        flagged_by_pair.setdefault((f.facility_id, f.medicine_id), []).append(f)

    # ---- detection and lead time, per stock-out
    det: Counter[str] = Counter()
    leads: list[int] = []
    scored = [e for e in stockouts if e.start >= first_day]
    for e in scored:
        lo = e.start - timedelta(days=WARN_WINDOW_DAYS)
        hits = [
            f
            for f in flagged_by_pair.get((e.facility_id, e.medicine_id), ())
            if lo <= f.day <= e.end
        ]
        if not hits:
            det["missed"] += 1
            continue
        lead = (e.start - min(h.day for h in hits)).days
        leads.append(lead)
        det[
            "warned_a_week_ahead"
            if lead >= 7
            else "warned_under_a_week"
            if lead > 0
            else "caught_during"
        ] += 1

    # ---- false alarms and record faults
    fa: Counter[str] = Counter()
    faults_by_key = {(f.day, f.facility_id, f.medicine_id): f for f in run.record_faults}
    rec: Counter[str] = Counter()
    for (day, fid, mid), cls in classified.items():
        phys_prev = day - timedelta(days=1)
        use = max(0.05, run.true_daily_use(fid, mid, phys_prev))
        cover = run.physical_qty(fid, mid, phys_prev) / use
        window_hit = any(
            e.start <= day + timedelta(days=14) and e.end >= day
            for e in by_pair.get((fid, mid), ())
        )
        is_fault = (day, fid, mid) in faults_by_key
        if is_fault:
            rec["fault_readings"] += 1
            rec[f"fault_{cls.value}"] += 1
        if window_hit or cover < HEALTHY_COVER_DAYS:
            continue
        healthy += 1
        if cls is Classification.NO_SHORTAGE:
            continue
        key = "from_a_record_fault" if is_fault else "unexplained"
        fa[key] += 1
        fa[f"{key}_{cls.value}"] += 1

    # ---- precision: what was true of the pair when the core flagged it
    prec: Counter[str] = Counter()
    for f in flags:
        eps = by_pair.get((f.facility_id, f.medicine_id), ())
        ahead = f.day + timedelta(days=WARN_WINDOW_DAYS)
        close = [e for e in eps if e.start <= ahead and f.day <= e.end]
        if any(e.stockout for e in close):
            prec["stockout_followed_or_under_way"] += 1
        elif close:
            prec["near_miss"] += 1
        else:
            prec["neither"] += 1

    # ---- cause accuracy: flags raised on the way into a real stock-out
    conf: dict[str, Counter[str]] = {c.value: Counter() for c in CAUSES}
    right = total = right_known = total_known = 0
    for e in stockouts:
        lo = e.start - timedelta(days=14)
        in_window = [
            f
            for f in flagged_by_pair.get((e.facility_id, e.medicine_id), ())
            if lo <= f.day <= e.end
        ]
        for f in in_window:
            conf[e.cause.value][f.cause.value] += 1
            total += 1
            right += f.cause is e.cause
            if e.cause is not RootCause.UNKNOWN:
                total_known += 1
                right_known += f.cause is e.cause

    # ---- plan safety against the shelf, not against the reports
    safe: Counter[str] = Counter()
    outcomes: Counter[str] = Counter()
    for f in flags:
        outcomes[f.outcome] += 1
        if not f.option_lines:
            continue
        safe["plans_with_a_transfer"] += 1
        phys_day = f.day - timedelta(days=1)
        phantom = unsafe = False
        for source, qty in f.option_lines:
            have = run.physical_qty(source, f.medicine_id, phys_day)
            use = run.true_daily_use(source, f.medicine_id, phys_day)
            if have < qty:
                phantom = True
            elif have - qty < SAFETY_FLOOR_DAYS * use:
                unsafe = True
        safe["phantom_stock"] += phantom
        safe["would_leave_source_short"] += unsafe and not phantom
        safe["safe"] += not (phantom or unsafe)

    return YearReport(
        seed=run.config.seed,
        snapshots=len({d for d, _, _ in classified}),
        pair_weeks=len(classified),
        stockouts=len(scored),
        near_misses=sum(1 for e in run.episodes if not e.stockout),
        flagged=len(flags),
        flag_precision=dict(prec),
        detection=dict(det),
        lead_days_median=_pct(leads, 0.5),
        lead_days_p25=_pct(leads, 0.25),
        healthy_pair_weeks=healthy,
        false_alarms=dict(fa),
        record_faults=dict(rec),
        cause_confusion={k: dict(v) for k, v in conf.items() if v},
        cause_accuracy=(right / total) if total else None,
        cause_accuracy_known=(right_known / total_known) if total_known else None,
        plan_safety=dict(safe),
        outcomes=dict(outcomes),
        episodes_by_cause=dict(Counter(e.cause.value for e in stockouts)),
    )


def _share(n: int, whole: int) -> str:
    return f"{n:5}  {n / max(1, whole):6.1%}"


def render(r: YearReport) -> str:
    out = [
        f"district-year, seed {r.seed}: {r.snapshots} weekly snapshots, "
        f"{r.pair_weeks:,} facility-medicine-weeks",
        f"truth: {r.stockouts} stock-outs (patients turned away) and {r.near_misses} near-misses; "
        f"stock-out causes {r.episodes_by_cause}",
    ]
    d = r.detection
    n = sum(d.values())
    out.append("\nDETECTION (the core flagged the pair before or during the stock-out)")
    for k in ("warned_a_week_ahead", "warned_under_a_week", "caught_during", "missed"):
        out.append(f"  {k:30} {_share(d.get(k, 0), n)}")
    out.append(
        f"  warning time, days: median {r.lead_days_median}, 25th percentile "
        f"{r.lead_days_p25} (sampled weekly)"
    )

    pr = r.flag_precision
    out.append(
        f"\nPRECISION of {r.flagged:,} flags (about {r.flagged // max(1, r.snapshots)} a week)"
    )
    for k in ("stockout_followed_or_under_way", "near_miss", "neither"):
        out.append(f"  {k:30} {_share(pr.get(k, 0), sum(pr.values()))}")

    fa = r.false_alarms
    out.append(f"\nFALSE ALARMS in {r.healthy_pair_weeks:,} healthy facility-medicine-weeks")
    out.append(
        f"  unexplained                    {_share(fa.get('unexplained', 0), r.healthy_pair_weeks)}"
    )
    out.append(f"  from a record fault            {fa.get('from_a_record_fault', 0):5}")

    rf = r.record_faults
    wrong = rf.get("fault_readings", 0)
    out.append(f"\nRECORD FAULTS: {wrong} readings were wrong; the core said:")
    for label, key in (
        ("confirmed shortage", "fault_confirmed_shortage"),
        ("needs verification", "fault_alert_needs_verification"),
        ("no shortage", "fault_no_shortage"),
    ):
        out.append(f"  {label:30} {_share(rf.get(key, 0), wrong)}")

    out.append("\nCAUSE (rules path; row = truth, then what the core said)")
    for truth, row in r.cause_confusion.items():
        out.append(f"  {truth:24} {row}")
    overall = "n/a" if r.cause_accuracy is None else f"{r.cause_accuracy:.1%}"
    known = "n/a" if r.cause_accuracy_known is None else f"{r.cause_accuracy_known:.1%}"
    out.append(f"  right {overall} overall; {known} where the truth had a dominant cause")

    s = r.plan_safety
    t = s.get("plans_with_a_transfer", 0)
    out.append(f"\nPLAN SAFETY against the shelf ({t} plans with a transfer)")
    for label, key in (
        ("safe", "safe"),
        ("would leave the source short", "would_leave_source_short"),
        ("drew on stock that was not there", "phantom_stock"),
    ):
        out.append(f"  {label:32} {_share(s.get(key, 0), t)}")
    out.append(f"\nPLAN OUTCOMES {r.outcomes}")
    return "\n".join(out)
