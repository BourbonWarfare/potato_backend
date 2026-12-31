import uuid
from dataclasses import dataclass
from typing import Any

from bw.web_event import BaseEvent


class MissionEvent(BaseEvent, namespace='mission', abstract=True):
    pass


@dataclass
class MissionUploadEvent(MissionEvent, event='uploaded'):
    mission: uuid.UUID
    iteration: uuid.UUID

    def data(self) -> dict[str, Any]:
        return {'mission': self.mission, 'iteration': self.iteration}


@dataclass
class MissionMergedEvent(MissionEvent, event='merged'):
    """Post-commit notification; consumers should resolve lineage in case of a later merge."""

    server: str
    mission_uuid: uuid.UUID
    primary_mission_uuid: uuid.UUID
    source_mission_uuids: list[uuid.UUID]

    def data(self) -> dict[str, Any]:
        return {
            'server': self.server,
            'mission_uuid': self.mission_uuid,
            'primary_mission_uuid': self.primary_mission_uuid,
            'source_mission_uuids': self.source_mission_uuids,
        }


@dataclass
class IterationReviewedEvent(MissionEvent, event='reviewed'):
    iteration: uuid.UUID
    review: uuid.UUID

    def data(self) -> dict[str, Any]:
        return {'iteration': self.iteration, 'review': self.review}


@dataclass
class IterationCosignedEvent(MissionEvent, event='cosigned'):
    review: uuid.UUID

    def data(self) -> dict[str, Any]:
        return {'review': self.review}
