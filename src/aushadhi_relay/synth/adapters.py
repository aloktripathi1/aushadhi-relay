"""Turn a synthetic World into the plain `CaseInputs` the deterministic core consumes."""

from __future__ import annotations

from aushadhi_relay.core.inputs import CaseInputs
from aushadhi_relay.synth.world import World


def case_inputs(world: World, recipient_id: str, medicine_id: str) -> CaseInputs:
    medicine = next(m for m in world.medicines if m.id == medicine_id)
    return CaseInputs(
        now=world.now,
        recipient=world.facility(recipient_id),
        medicine=medicine,
        facilities={f.id: f for f in world.facilities},
        stock=[b for b in world.stock if b.medicine_id == medicine_id],
        consumption=[c for c in world.consumption if c.medicine_id == medicine_id],
        commitments=[c for c in world.commitments if c.medicine_id == medicine_id],
        procurement=[p for p in world.procurement if p.medicine_id == medicine_id],
        notes=[n for n in world.notes if n.medicine_id in (None, medicine_id)],
    )
