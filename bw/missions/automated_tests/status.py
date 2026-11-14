from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class Status(StrEnum):
    PENDING = 'Pending'
    RUNNING = 'Running'
    PASSED = 'Passed'
    INFO = 'Info'
    FAILED = 'Failed'

    def has_run(self) -> bool:
        return self not in [Status.PENDING, Status.RUNNING]

    def has_passed(self) -> bool:
        return self in [Status.PASSED, Status.INFO]

    def has_failed(self) -> bool:
        return self in [Status.FAILED]


@dataclass
class Result:
    status: Status
    reason: str
    notes: dict[str, Any]
