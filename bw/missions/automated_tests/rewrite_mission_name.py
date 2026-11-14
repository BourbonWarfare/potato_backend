import re
from pathlib import Path

from bw.missions.automated_tests.status import Result, Status
from bw.missions.automated_tests.test import Test
from bw.missions.missions import MissionStore, MissionTypeStore
from bw.missions.pbo import MissionFile
from bw.models.missions import Iteration
from bw.state import State

MISSION_VERSION_REGEX = re.compile('[vV][0-9]*$')
MISSION_TYPE_REGEX = re.compile('([cC][oO]+[pP]?|[tT][vV][tT]|[fF][oO][fF]|[aA][hH]|[lL][cC])[0-9]*')


def does_text_have_version(text: str) -> bool:
    result = MISSION_VERSION_REGEX.search(text)
    return bool(result)


def does_text_have_type(text: str) -> bool:
    result = MISSION_TYPE_REGEX.search(text)
    return bool(result)


class RewriteMissionName(Test):
    @staticmethod
    def name() -> str:
        return 'Rewrite Mission Name'

    @staticmethod
    def run(iteration: Iteration, mission_file: MissionFile, mission_directory: Path) -> Result:
        errors = []
        if not does_text_have_version(mission_file.file_name):
            errors.append('Version not present')

        if not does_text_have_type(mission_file.file_name):
            errors.append('Mission type not present')

        if errors:
            return Result(Status.FAILED, 'File does not have version or type', notes={'errors': errors})
        else:
            return Result(Status.PASSED, 'File has version and type', notes={})

    @staticmethod
    def mutate(iteration: Iteration, mission_file: MissionFile, mission_directory: Path) -> MissionFile:
        version_number = iteration.iteration
        mission_type_id = MissionStore().mission_with_iteration(State.state, iteration).mission_type
        mission_type = MissionTypeStore().mission_type_from_tag(State.state, mission_type_id)

        mission_file.file_name = MISSION_TYPE_REGEX.sub(
            f'{mission_type.short_name}{iteration.desired_player_count}', mission_file.file_name
        )
        mission_file.file_name = MISSION_VERSION_REGEX.sub(f'V{version_number}', mission_file.file_name)

        return mission_file
