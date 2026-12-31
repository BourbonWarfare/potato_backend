import datetime
import uuid
from dataclasses import dataclass

from bw.missions.category import MissionCategory


@dataclass
class MissionTypeResponse:
    name: str
    signoffs_required: int
    tag: int


@dataclass
class MissionTypeCatalogEntry(MissionTypeResponse):
    category: MissionCategory


@dataclass
class MissionResponse:
    uuid: uuid.UUID
    server: str
    creation_date: datetime.datetime
    author_uuid: uuid.UUID
    author_name: str
    title: str
    map: str
    mission_type: MissionTypeResponse
    special_flags: dict


@dataclass
class MissionIterationResponse:
    uuid: uuid.UUID
    mission: MissionResponse
    min_player_count: int
    max_player_count: int
    desired_player_count: int
    safe_start_length: int
    mission_length: int
    upload_date: datetime.datetime
    filename: str
    bwmf_version: str
    iteration: int
    changelog: str


@dataclass
class IterationResponse:
    uuid: uuid.UUID
    min_player_count: int
    max_player_count: int
    desired_player_count: int
    safe_start_length: int
    mission_length: int
    upload_date: datetime.datetime
    filename: str
    bwmf_version: str
    iteration: int
    changelog: str


@dataclass
class MovedIteration:
    iteration_uuid: uuid.UUID
    source_mission_uuid: uuid.UUID
    old_iteration: int
    new_iteration: int


@dataclass
class MissionMergeResponse:
    server: str
    mission_uuid: uuid.UUID
    primary_mission_uuid: uuid.UUID
    source_mission_uuids: list[uuid.UUID]
    iteration_count: int
    iterations: list[MovedIteration]


@dataclass
class MissionLineageResponse:
    server: str
    mission_uuid: uuid.UUID
    primary_mission_uuid: uuid.UUID | None
    retired_mission_uuids: list[uuid.UUID]


@dataclass
class MergeCandidate:
    mission_uuid: uuid.UUID
    title: str
    creation_date: datetime.datetime
