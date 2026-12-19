from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class AutoUpdateOutcome(StrEnum):
    UPDATED = 'updated'
    DEFERRED = 'deferred'
    NOT_UPDATED = 'not_updated'
    FAILED = 'failed'


@dataclass(frozen=True, slots=True)
class AutoUpdateResult:
    auto_update: AutoUpdateOutcome
    affected_servers: list[str] | None = None


class WorkshopId:
    id_: str

    def __init__(self, value: Any):
        self.id_ = str(value)

    @property
    def id(self) -> str:
        return self.id_

    def __str__(self) -> str:
        return self.id

    def __repr__(self) -> str:
        return f'wid({self.id})'

    def __eq__(self, other: object) -> bool:
        if isinstance(other, WorkshopId):
            return other.id == self.id
        return str(other) == self.id

    def __ne__(self, other: object) -> bool:
        if isinstance(other, WorkshopId):
            return other.id != self.id
        return str(other) != self.id

    def __hash__(self) -> int:
        return hash(self.id)
