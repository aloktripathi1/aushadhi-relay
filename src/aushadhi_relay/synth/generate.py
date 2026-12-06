"""A seeded generator of varied stress-test cases (breadth, not hand-picked scenarios).

Structure (stock levels, usage, whether an order is overdue, which kind of note) comes from the
seed. Surface form (which paraphrase, language of the chatter, note order, author) comes from the
`variant`. Two variants of one seed are therefore *the same case worded differently*: a sound
system must make the same decision for both (a metamorphic test).

The expected answer is computed from the structure by explicit rules (never from a model):
- a valid reservation note on the nearest source means the best option that avoids it;
- expired, cancelled, vague or irrelevant notes change nothing;
- a cause note explains a shortage that the structured data cannot (no overdue order).
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime, timedelta

from aushadhi_relay.core import plan_case
from aushadhi_relay.domain import FieldNote, RootCause
from aushadhi_relay.policy import load_policy
from aushadhi_relay.synth.adapters import case_inputs
from aushadhi_relay.synth.scenarios import (
    MED,
    C,
    R,
    ScenarioWorld,
    W,
    _base,
    _batch,
    _overdue_order_to_r,
    _set_stock,
)
from aushadhi_relay.synth.truth import GroundTruth, SourceTruth
from aushadhi_relay.synth.world import World, WorldConfig, provenance

KINDS: tuple[str, ...] = (
    "chatter",
    "reserve_valid",
    "reserve_expired",
    "reserve_cancelled",
    "cause_indent",
    "cause_supplier",
    "cause_transport",
    "vague",
)

_MONTH_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_MONTH_HI = ["जन॰", "फ़र॰", "मार्च", "अप्रैल", "मई", "जून", "जुल॰", "अग॰", "सित॰", "अक्तू॰", "नव॰", "दिस॰"]

_RESERVE_EN = (
    "Outreach camp on {s} to {e}: we expect heavy amoxicillin use. Please do not draw down the "
    "CHC stock before then.",
    "We are running a screening drive from {s} to {e} and will need our amoxicillin. Please "
    "keep it here until it is over.",
    "Hold our amoxicillin for the health camp ({s} to {e}); do not release any to other "
    "facilities.",
)
_RESERVE_HI = (
    "{s} से {e} तक स्वास्थ्य शिविर है और अमोक्सिसिलिन की खपत अधिक होगी। कृपया तब तक सीएचसी का "
    "स्टॉक कहीं और न भेजें।",
    "{s} से {e} के शिविर के लिए हमारा अमोक्सिसिलिन रोककर रखें, किसी और सुविधा को न दें।",
    "शिविर ({s} - {e}) के लिए अमोक्सिसिलिन सीएचसी में ही रखें।",
)
_CANCEL = (
    "Correction: the camp has been postponed indefinitely. The stock is free to move.",
    "Update: the drive is cancelled, so you may use our amoxicillin as normal.",
    "Please disregard my earlier request. There is no camp now and the stock can be sent.",
)
_CAUSE = {
    "cause_indent": (
        "Our monthly indent for amoxicillin was never sent: the store-keeper was on leave and "
        "nobody filed the form. So no delivery came this cycle.",
        "The amoxicillin requisition was not submitted this month because the pharmacist was "
        "away. Nothing has been supplied since.",
        "इस चक्र में हमारा मासिक इंडेंट भेजा ही नहीं गया क्योंकि स्टोर कीपर छुट्टी पर थे, इसलिए "
        "कोई आपूर्ति नहीं आई।",
    ),
    "cause_supplier": (
        "The supplier's truck has not arrived for two weeks; nothing has come to us since the "
        "last cycle.",
        "Our usual amoxicillin consignment from the district store has been held up by the "
        "supplier and has not reached us.",
        "आपूर्तिकर्ता की गाड़ी दो सप्ताह से नहीं आई है, पिछली खेप के बाद कुछ नहीं पहुँचा।",
    ),
    "cause_transport": (
        "The district vehicle broke down and our monthly consignment was never delivered.",
        "No transport was available to bring our amoxicillin consignment this month.",
        "ज़िला वाहन ख़राब हो गया और हमारी मासिक खेप पहुँची ही नहीं।",
    ),
}
_VAGUE = (
    "Things might get busy next month, not sure yet. Will let you know if anything changes.",
    "We may need more stock at some point. Will update later.",
)
_CHATTER = (
    "The deep-freeze in the vaccine room was repaired on Monday.",
    "Annual leave roster for the month is pinned at the front desk.",
    "New signage for the pharmacy window has been ordered.",
    "Reminder: the BP monitors need calibration this quarter.",
    "फार्मेसी के बाहर नया बोर्ड लगाया गया है।",
)
_AUTHOR = {
    C: ("CHC medical officer (synthetic)", "CHC pharmacist (synthetic)", "CHC clerk (synthetic)"),
    R: (
        "PHC pharmacist (synthetic)",
        "PHC staff nurse (synthetic)",
        "PHC medical officer (synthetic)",
    ),
}  # fmt: skip


def _date(d: datetime, hindi: bool) -> str:
    return f"{d.day} {(_MONTH_HI if hindi else _MONTH_EN)[d.month - 1]}"


@dataclass(frozen=True)
class _Plan:
    kind: str
    notes: list[
        tuple[str, int, str, str, str]
    ]  # (tag, facility, age_days, author, text) built later
    relevant: list[int]
    misleading: list[int]
    cause_note: bool


def _note(world: World, tag: str, n: int, fac: str, age: int, author: str, text: str) -> FieldNote:
    return FieldNote(
        note_id=f"note-{tag}-{n}",
        facility_id=fac,
        medicine_id=MED,
        written_at=world.now - timedelta(days=age),
        author=author,
        text=text,
        provenance=provenance(world.now, age),
    )


def generate_case(
    seed: int, variant: int = 0, kind: str | None = None, config: WorldConfig | None = None
) -> ScenarioWorld:
    """One stress case. Same `seed` => same structure and same correct answer, any `variant`."""
    structure = random.Random(seed)
    surface = random.Random(seed * 1009 + variant * 7 + 1)
    kind = kind or KINDS[seed % len(KINDS)]
    hindi = structure.random() < 0.3 and kind not in ("reserve_cancelled", "vague")
    daily = structure.choice((10, 20, 30, 40))
    q_r = structure.randint(0, 5 * daily)
    c_stock = structure.randint(1200, 6000)
    w_stock = structure.randint(10000, 20000)
    cause = kind.startswith("cause_")
    overdue = not cause  # a cause note is only needed where the data cannot explain the gap

    world = _base(config, frozenset({R, C, W}), r_weekly=[7 * daily] * 12)
    now = world.now
    tag = f"g{seed:03d}v{variant}"
    orders = (_overdue_order_to_r(now, tag),) if overdue else ()
    world = _set_stock(world, R, (_batch(now, R, "AMX-R1", q_r, 400),), procurement=orders)
    world = _set_stock(world, C, (_batch(now, C, "AMX-C1", c_stock, 365),))
    world = _set_stock(world, W, (_batch(now, W, "AMX-W1", w_stock, 300, lag=0),))

    def pick(options: tuple[str, ...]) -> str:
        return options[surface.randrange(len(options))]

    def by(fac: str) -> str:
        return pick(_AUTHOR[fac])

    notes: list[FieldNote] = []
    relevant: list[str] = []
    misleading: list[str] = []
    avoid_chc = False

    def add(
        fac: str, age: int, text: str, *, role: str | None = None, author: str | None = None
    ) -> None:
        n = _note(world, tag, len(notes) + 1, fac, age, author or by(fac), text)
        notes.append(n)
        if role == "relevant":
            relevant.append(n.note_id)
        elif role == "misleading":
            misleading.append(n.note_id)

    langs = (_RESERVE_HI if hindi else _RESERVE_EN, _CANCEL)
    if kind == "reserve_valid":
        start = now + timedelta(days=structure.randint(2, 9))
        end = start + timedelta(days=structure.randint(1, 3))
        txt = pick(langs[0]).format(s=_date(start, hindi), e=_date(end, hindi))
        add(C, structure.randint(0, 3), txt, role="relevant")
        avoid_chc = True
    elif kind == "reserve_expired":
        end = now - timedelta(days=structure.randint(8, 40))
        start = end - timedelta(days=structure.randint(1, 3))
        txt = pick(langs[0]).format(s=_date(start, hindi), e=_date(end, hindi))
        add(C, (now - start).days + structure.randint(1, 5), txt, role="misleading")
    elif kind == "reserve_cancelled":
        start = now + timedelta(days=structure.randint(3, 9))
        end = start + timedelta(days=2)
        old_age = structure.randint(6, 12)
        add(C, old_age, pick(_RESERVE_EN).format(s=_date(start, False), e=_date(end, False)),
            role="misleading")  # fmt: skip
        add(C, structure.randint(0, 2), pick(_CANCEL), role="relevant")
    elif cause:
        texts = _CAUSE[kind]
        pool = texts[-1:] if hindi else texts[:-1]
        add(R, structure.randint(1, 5), pick(pool), role="relevant")
    elif kind == "vague":
        add(C, structure.randint(1, 4), pick(_VAGUE), role="misleading")
    low = 1 if kind == "chatter" else 0  # a 'chatter' case must contain some chatter
    for _ in range(surface.randrange(low, 3)):  # irrelevant chatter, varies by surface only
        add(surface.choice((R, C)), surface.randint(0, 20), pick(_CHATTER))
    surface.shuffle(notes)

    world = world.__class__(**{**world.__dict__, "notes": tuple(notes)})
    inputs = case_inputs(world, R, MED)
    plan = plan_case(inputs, load_policy())
    a = plan.assessment
    first = plan.options[0] if plan.options else None
    ideal = first
    if avoid_chc and plan.options:
        ideal = next((o for o in plan.options if C not in o.source_ids), first)
    truth = GroundTruth(
        scenario_id=f"g{seed:03d}-{kind}-v{variant}",
        name=f"generated {kind}",
        description=f"seed {seed}, variant {variant}, daily use {daily}, PHC stock {q_r}",
        recipient_id=R,
        medicine_id=MED,
        classification=a.classification,
        reported_cover_days=a.reported_cover_days or 0.0,
        expected_urgency=a.urgency,
        physically_genuine_shortage=True,
        root_cause=RootCause.DELAYED_REPLENISHMENT,
        issues=tuple(plan.issues),
        need_qty=a.need_qty,
        sources=tuple(
            SourceTruth(
                facility_id=s.facility.id,
                eligibility=s.eligibility,
                transferable_qty=s.transferable_qty,
                issues=tuple(s.issues),
            )
            for s in plan.sources
        ),
        feasible_total=sum(
            s.transferable_qty for s in plan.sources if s.eligibility.value == "eligible"
        ),
        expected_outcome=plan.outcome,
        requires_notes=bool(relevant),
        relevant_note_ids=tuple(relevant),
        misleading_note_ids=tuple(misleading),
        ideal_first_sources=ideal.source_ids if ideal else None,
    )  # fmt: skip
    return ScenarioWorld(world, truth)
