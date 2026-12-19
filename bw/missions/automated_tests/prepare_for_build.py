import re
import shutil
import tempfile
from collections.abc import Collection
from pathlib import Path

from bw.missions.automated_tests.rewrite_mission_name import RewriteMissionName
from bw.missions.automated_tests.status import Result, Status
from bw.missions.automated_tests.test import Test
from bw.missions.pbo import MissionFile
from bw.models.missions import Iteration

TO_DELETE = (
    '.editorconfig',
    '.git',
    '.github',
    '.gitattributes',
    '.gitignore',
    'cleanup.bat',
    'README.md',
)

REQUIRED_FILES = (
    'CfgLoadouts.hpp',
    'description.ext',
    'init.sqf',
    'mission.sqm',
)

REQUIRED_FOLDERS = (
    'Loadouts',
    'cfg',
)

LOADOUT_REGEX = re.compile(r'^\s*#include "Loadouts[\\/](?P<name>(?:[\\/]?[^"\\/])+\.hpp)"')


def _strip_comments(source: str) -> str:
    """Remove SQF/config comments while preserving quoted strings and newlines."""
    result = []
    in_block_comment = False
    in_string = False
    i = 0

    while i < len(source):
        char = source[i]
        next_char = source[i + 1] if i + 1 < len(source) else ''

        if in_block_comment:
            if char == '*' and next_char == '/':
                in_block_comment = False
                i += 2
                continue

            # Preserve newlines so removing comments cannot concatenate lines.
            if char in '\r\n':
                result.append(char)

            i += 1
            continue

        if in_string:
            result.append(char)

            if char == '"':
                if next_char == '"':
                    # SQF/config escaped double quote.
                    result.append(next_char)
                    i += 2
                    continue

                in_string = False

            i += 1
            continue

        if char == '"':
            in_string = True
            result.append(char)
            i += 1
            continue

        if char == '/' and next_char == '/':
            # Skip until the end of the line.
            while i < len(source) and source[i] not in '\r\n':
                i += 1
            continue

        if char == '/' and next_char == '*':
            in_block_comment = True
            i += 2
            continue

        result.append(char)
        i += 1

    if in_block_comment:
        raise ValueError('Unclosed block comment')

    return ''.join(result)


def _remove_comments_and_blank_lines(source: str) -> str:
    """Remove comments and empty lines without changing line endings."""
    source = _strip_comments(source)

    return ''.join(line for line in source.splitlines(keepends=True) if line.strip(' \t\r\n'))


def _clean_file(path: Path) -> None:
    """Clean a source file and copy the cleaned contents over the original."""
    with path.open('r', encoding='utf-8', newline='') as source:
        contents = source.read()

    cleaned = _remove_comments_and_blank_lines(contents)

    if cleaned == contents:
        return

    temp_path = None

    try:
        with tempfile.NamedTemporaryFile(
            mode='w',
            encoding='utf-8',
            newline='',
            dir=path.parent,
            delete=False,
        ) as copy:
            temp_path = Path(copy.name)
            copy.write(cleaned)

        shutil.copy2(temp_path, path)

    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()


def _remove_path(path: Path) -> None:
    """Remove a file, directory, or symlink if it exists."""
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


class PrepareForBuild(Test):
    @staticmethod
    def name() -> str:
        return 'Prepare for build'

    @staticmethod
    def depends_on() -> Collection[type[Test]]:
        return [RewriteMissionName]

    @staticmethod
    def run(
        iteration: Iteration,
        mission_file: MissionFile,
        mission_directory: Path,
    ) -> Result:
        missing = []

        for file in REQUIRED_FILES:
            if not (mission_directory / file).is_file():
                missing.append(file)

        for folder in REQUIRED_FOLDERS:
            if not (mission_directory / folder).is_dir():
                missing.append(folder)

        if missing:
            return Result(
                Status.FAILED,
                'Missing required files or folders',
                notes={'missing': missing},
            )

        return Result(Status.PASSED, '', notes={})

    @staticmethod
    def mutate(
        iteration: Iteration,
        mission_file: MissionFile,
        mission_directory: Path,
    ) -> MissionFile:
        loadouts_directory = mission_directory / 'Loadouts'

        # Find all referenced loadouts.
        used_loadouts = set()
        loadouts_to_process = []

        with (mission_directory / 'CfgLoadouts.hpp').open(
            'r',
            encoding='utf-8',
        ) as cfg_loadouts:
            for line in cfg_loadouts:
                match = LOADOUT_REGEX.search(line)
                if match:
                    loadouts_to_process.append(match.group('name'))

        # Recursively find referenced loadouts.
        seen_loadouts = set()

        while loadouts_to_process:
            file = loadouts_to_process.pop()

            if file in seen_loadouts:
                continue

            seen_loadouts.add(file)
            used_loadouts.add(file.casefold())

            loadout_path = loadouts_directory / file
            if not loadout_path.exists():
                continue

            with loadout_path.open(encoding='utf-8') as cfg:
                for line in cfg:
                    match = LOADOUT_REGEX.search(line)

                    if match:
                        loadouts_to_process.append(match.group('name'))

        # Remove unused loadouts.
        for path in loadouts_directory.rglob('*.hpp'):
            if path.name.casefold() not in used_loadouts:
                path.unlink()

        # Remove files and directories that should not be included in the build.
        for name in TO_DELETE:
            _remove_path(mission_directory / name)

        # Remove comments and blank lines from source files.
        extensions = {'.hpp', '.sqf', '.ext'}

        for path in mission_directory.rglob('*'):
            if path.is_file() and path.suffix.lower() in extensions:
                _clean_file(path)

        return mission_file
