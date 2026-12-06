"""An invented medicine catalogue for the synthetic district.

Everything here is SYNTHETIC: names are realistic generics so the demo reads naturally, but
strengths, pack sizes, criticality and usage rates are invented and carry no clinical or
policy authority (D-016). Several items (oxytocin, insulin, vaccines) need a cold chain in
reality; cold-chain feasibility is a documented limitation, not modelled.
"""

from __future__ import annotations

from dataclasses import dataclass

from aushadhi_relay.domain import Criticality, FacilityType, Medicine

PHC, CHC = FacilityType.PHC, FacilityType.CHC
_PC = frozenset({PHC, CHC})
_C = frozenset({CHC})


@dataclass(frozen=True)
class MedicineSpec:
    medicine: Medicine
    daily_use_phc: float  # typical units/day at an average-sized PHC (0 if not stocked there)
    daily_use_chc: float


def _m(
    slug: str,
    name: str,
    form: str,
    strength: str,
    pack: int,
    crit: Criticality,
    tiers: frozenset[FacilityType],
    phc: float,
    chc: float,
) -> MedicineSpec:
    med = Medicine(
        id=f"med-{slug}",
        name=name,
        form=form,
        strength=strength,
        pack_size=pack,
        criticality=crit,
        edl_tiers=tiers,
    )
    return MedicineSpec(med, phc, chc)


S, E, L = Criticality.STANDARD, Criticality.ESSENTIAL, Criticality.LIFE_SAVING

CATALOG: tuple[MedicineSpec, ...] = (
    _m("paracetamol-500", "Paracetamol", "tablet", "500 mg", 10, S, _PC, 60, 150),
    _m("paracetamol-syrup", "Paracetamol", "syrup", "125 mg/5 ml", 1, S, _PC, 6, 15),
    _m("amoxicillin-500", "Amoxicillin", "capsule", "500 mg", 10, E, _PC, 25, 100),
    _m("amoxicillin-syrup", "Amoxicillin", "dry syrup", "125 mg/5 ml", 1, E, _PC, 5, 15),
    _m("azithromycin-500", "Azithromycin", "tablet", "500 mg", 3, E, _PC, 10, 35),
    _m("cotrimoxazole-480", "Cotrimoxazole", "tablet", "480 mg", 10, E, _PC, 15, 45),
    _m("metronidazole-400", "Metronidazole", "tablet", "400 mg", 10, S, _PC, 20, 55),
    _m("ciprofloxacin-500", "Ciprofloxacin", "tablet", "500 mg", 10, E, _PC, 10, 30),
    _m("ors-sachet", "Oral rehydration salts", "powder sachet", "WHO formula", 25, L, _PC, 25, 60),
    _m("zinc-20", "Zinc sulphate", "dispersible tablet", "20 mg", 10, E, _PC, 12, 30),
    _m("ifa-tablet", "Iron + folic acid", "tablet", "100 mg/500 mcg", 100, E, _PC, 70, 140),
    _m("folic-acid-5", "Folic acid", "tablet", "5 mg", 10, S, _PC, 8, 20),
    _m("calcium-500", "Calcium carbonate", "tablet", "500 mg", 10, S, _PC, 35, 80),
    _m("metformin-500", "Metformin", "tablet", "500 mg", 10, E, _PC, 60, 150),
    _m("glimepiride-1", "Glimepiride", "tablet", "1 mg", 10, S, _PC, 15, 45),
    _m("amlodipine-5", "Amlodipine", "tablet", "5 mg", 10, E, _PC, 50, 130),
    _m("atenolol-50", "Atenolol", "tablet", "50 mg", 10, S, _PC, 20, 55),
    _m("enalapril-5", "Enalapril", "tablet", "5 mg", 10, E, _PC, 15, 45),
    _m("atorvastatin-10", "Atorvastatin", "tablet", "10 mg", 10, S, _PC, 12, 40),
    _m("salbutamol-inhaler", "Salbutamol", "inhaler", "100 mcg/dose", 1, E, _PC, 3, 10),
    _m("salbutamol-4", "Salbutamol", "tablet", "4 mg", 10, S, _PC, 8, 22),
    _m("pantoprazole-40", "Pantoprazole", "tablet", "40 mg", 10, S, _PC, 25, 60),
    _m("cetirizine-10", "Cetirizine", "tablet", "10 mg", 10, S, _PC, 25, 60),
    _m("ibuprofen-400", "Ibuprofen", "tablet", "400 mg", 10, S, _PC, 25, 70),
    _m("oxytocin-10", "Oxytocin", "injection", "10 IU/ml", 10, L, _PC, 1, 6),
    _m("mgso4-50", "Magnesium sulphate", "injection", "50%", 10, L, _PC, 0.5, 3),
    _m("insulin-40", "Human insulin", "injection vial", "40 IU/ml", 1, L, _C, 0, 6),
    _m("asv-polyvalent", "Anti-snake venom", "injection vial", "polyvalent", 1, L, _C, 0, 0.5),
    _m("antirabies-vaccine", "Anti-rabies vaccine", "injection vial", "1 ml", 1, E, _PC, 1, 5),
    _m("saline-09", "Sodium chloride", "infusion", "0.9% 500 ml", 1, E, _PC, 10, 40),
)

BY_ID: dict[str, MedicineSpec] = {s.medicine.id: s for s in CATALOG}
