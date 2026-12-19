from abc import ABC, abstractmethod
from collections.abc import Collection
from pathlib import Path

from bw.missions.automated_tests.status import Result
from bw.missions.pbo import MissionFile
from bw.models.missions import Iteration


class Test(ABC):
    """
    An automated test. This is run against the mission, and can specify
    a dependency chain. Results are propogated to the child test.
    """

    @staticmethod
    @abstractmethod
    def name() -> str:
        pass

    @staticmethod
    def depends_on() -> Collection[type[Test]]:
        return []

    @staticmethod
    @abstractmethod
    def run(iteration: Iteration, mission_file: MissionFile, mission_directory: Path) -> Result:
        pass

    @staticmethod
    def mutate(iteration: Iteration, mission_file: MissionFile, mission_directory: Path) -> MissionFile:
        """
        Mutate the mission_file to edit parameters about it.
        """
        return mission_file
