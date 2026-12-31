from enum import StrEnum


class MissionStatus(StrEnum):
    ACTIVE = 'active'
    MERGED = 'merged'
    ABANDONED = 'abandoned'
