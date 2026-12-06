from __future__ import annotations

import json
from importlib import resources

from aushadhi_relay.cases import Actor, ActorKind
from aushadhi_relay.domain import Role
from aushadhi_relay.domain.types import DomainModel, Identifier


class User(DomainModel):
    id: Identifier
    name: str
    role: Role
    facility_id: Identifier | None = None

    def as_actor(self) -> Actor:
        return Actor(kind=ActorKind.HUMAN, id=self.id, role=self.role, facility_id=self.facility_id)


def load_users() -> dict[str, User]:
    raw = json.loads(
        resources.files("aushadhi_relay.auth").joinpath("data/demo-users.json").read_text("utf-8")
    )
    users = [User.model_validate(u) for u in raw["users"]]
    return {u.id: u for u in users}
