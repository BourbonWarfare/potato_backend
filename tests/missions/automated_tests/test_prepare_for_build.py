from pathlib import Path

import pytest

from bw.missions.automated_tests.prepare_for_build import (
    LOADOUT_REGEX,
    _clean_file,
    _remove_comments_and_blank_lines,
    _remove_path,
    _strip_comments,
)


def read_file(path: Path) -> str:
    with path.open('r', encoding='utf-8', newline='') as file:
        return file.read()


# ---------------------------------------------------------------------------
# _strip_comments
# ---------------------------------------------------------------------------

STRIP_COMMENT_TESTS = [
    # Empty input and no comments.
    ('', ''),
    ('hello world', 'hello world'),
    ('hello\nworld\n', 'hello\nworld\n'),
    # Single-line comments.
    ('// comment', ''),
    ('// comment\ncode', '\ncode'),
    ('code // comment', 'code '),
    ('code\n// comment\nmore code', 'code\n\nmore code'),
    # Block comments.
    ('/* comment */', ''),
    ('code /* comment */ more code', 'code  more code'),
    ('/* comment */code', 'code'),
    ('code/* comment */', 'code'),
    ('code /* comment */ more /* another */ code', 'code  more  code'),
    # Multiline block comments.
    (
        'before\n/* comment\nmore comment\n*/\nafter',
        'before\n\n\n\nafter',
    ),
    (
        'before /* comment\nmore comment */ after',
        'before \n after',
    ),
    ('/* comment\nmore comment */', '\n'),
    # Multiple block comments.
    ('a /* first */ b /* second */ c', 'a  b  c'),
    # Nested-looking comments are not nested.
    ('before /* outer /* inner */ after', 'before  after'),
    # Comment markers inside strings.
    ('"// not a comment"', '"// not a comment"'),
    ('"/* not a comment */"', '"/* not a comment */"'),
    (
        'code = "value // still a string";',
        'code = "value // still a string";',
    ),
    (
        'code = "value /* still a string */";',
        'code = "value /* still a string */";',
    ),
    # Escaped quotes inside strings.
    (
        'code = "value ""// not a comment""";',
        'code = "value ""// not a comment""";',
    ),
    (
        'code = "value ""/* not a comment */""";',
        'code = "value ""/* not a comment */""";',
    ),
    # Comments following strings.
    ('code = "value"; // comment', 'code = "value"; '),
    (
        'code = "value"; /* comment */ more;',
        'code = "value";  more;',
    ),
    # Block comments containing line comments.
    (
        'before /* // comment\nstill comment */ after',
        'before \n after',
    ),
    # CRLF line endings.
    (
        'before\r\n// comment\r\nafter\r\n',
        'before\r\n\r\nafter\r\n',
    ),
    (
        'before\r\n/* comment\r\nstill comment */\r\nafter',
        'before\r\n\r\n\r\nafter',
    ),
    # Lone carriage returns.
    ('before\r// comment\rafter', 'before\r\rafter'),
    # No trailing newline.
    ('code // comment', 'code '),
]


@pytest.mark.parametrize(
    'source,expected',
    STRIP_COMMENT_TESTS,
)
def test__strip_comments__removes_comments(source, expected):
    assert _strip_comments(source) == expected


@pytest.mark.parametrize(
    'source',
    [
        '/*',
        '/* unclosed comment',
        'before /* unclosed comment',
        '/* comment\nstill unclosed',
    ],
)
def test__strip_comments__raises_for_unclosed_block_comment(source):
    with pytest.raises(ValueError, match='Unclosed block comment'):
        _strip_comments(source)


# ---------------------------------------------------------------------------
# _remove_comments_and_blank_lines
# ---------------------------------------------------------------------------

REMOVE_COMMENTS_TESTS = [
    ('', ''),
    ('\n', ''),
    ('\n\n\n', ''),
    ('   \n\t\n', ''),
    ('code', 'code'),
    ('code\n', 'code\n'),
    ('code\n\nmore code\n', 'code\nmore code\n'),
    ('  code  \n', '  code  \n'),
    ('code // comment\nmore code\n', 'code \nmore code\n'),
    ('// comment\ncode\n', 'code\n'),
    ('/* comment */\ncode\n', 'code\n'),
    (
        'before\n/* comment\nstill comment */\nafter\n',
        'before\nafter\n',
    ),
    ('code1\n\n\t\ncode2', 'code1\ncode2'),
    ('code1\r\n\r\ncode2\r\n', 'code1\r\ncode2\r\n'),
    ('code // comment', 'code '),
]


@pytest.mark.parametrize(
    'source,expected',
    REMOVE_COMMENTS_TESTS,
)
def test__remove_comments_and_blank_lines__cleans_source(source, expected):
    assert _remove_comments_and_blank_lines(source) == expected


def test__remove_comments_and_blank_lines__preserves_indentation():
    source = '    first;\n        second;\n    third;\n'

    assert _remove_comments_and_blank_lines(source) == source


def test__remove_comments_and_blank_lines__preserves_code_after_block_comment():
    source = 'first; /* comment */ second;\n'

    assert _remove_comments_and_blank_lines(source) == ('first;  second;\n')


def test__remove_comments_and_blank_lines__raises_for_unclosed_comment():
    source = 'first;\n/* unclosed comment'

    with pytest.raises(ValueError, match='Unclosed block comment'):
        _remove_comments_and_blank_lines(source)


# ---------------------------------------------------------------------------
# _clean_file
# ---------------------------------------------------------------------------

CLEAN_FILE_TESTS = [
    ('', ''),
    ('code;\n', 'code;\n'),
    ('// comment\ncode;\n', 'code;\n'),
    ('code; // comment\n', 'code; \n'),
    ('code;\n\nmore;\n', 'code;\nmore;\n'),
    ('code;', 'code;'),
    ('code;\r\n// comment\r\n', 'code;\r\n'),
]


@pytest.mark.parametrize(
    'source,expected',
    CLEAN_FILE_TESTS,
)
def test__clean_file__cleans_file(tmp_path, source, expected):
    path = tmp_path / 'mission.sqf'
    path.write_text(source, encoding='utf-8', newline='')

    _clean_file(path)

    assert read_file(path) == expected


def test__clean_file__does_not_modify_unchanged_file(tmp_path):
    path = tmp_path / 'mission.sqf'
    path.write_text('code;\n', encoding='utf-8', newline='')

    original_stat = path.stat()
    original_contents = path.read_bytes()

    _clean_file(path)

    assert path.read_bytes() == original_contents
    assert path.stat().st_ino == original_stat.st_ino
    assert list(tmp_path.iterdir()) == [path]


def test__clean_file__replaces_contents_with_cleaned_file(tmp_path):
    path = tmp_path / 'mission.sqf'
    path.write_text('// comment\ncode;\n', encoding='utf-8', newline='')

    _clean_file(path)

    assert read_file(path) == 'code;\n'
    assert list(tmp_path.iterdir()) == [path]


def test__clean_file__removes_temporary_file_after_success(tmp_path):
    path = tmp_path / 'mission.sqf'
    path.write_text('// comment\ncode;\n', encoding='utf-8', newline='')

    _clean_file(path)

    assert path.exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ['mission.sqf']


def test__clean_file__preserves_line_endings(tmp_path):
    path = tmp_path / 'mission.sqf'
    path.write_bytes(b'first;\r\n// comment\r\nsecond;\r\n')

    _clean_file(path)

    assert path.read_bytes() == b'first;\r\nsecond;\r\n'


def test__clean_file__preserves_file_contents_when_no_changes_are_needed(
    tmp_path,
):
    path = tmp_path / 'mission.sqf'
    original = b'first;\r\nsecond;\r\n'
    path.write_bytes(original)

    _clean_file(path)

    assert path.read_bytes() == original


def test__clean_file__raises_for_unclosed_comment(tmp_path):
    path = tmp_path / 'mission.sqf'
    original = 'code;\n/* unclosed comment'
    path.write_text(original, encoding='utf-8', newline='')

    with pytest.raises(ValueError, match='Unclosed block comment'):
        _clean_file(path)

    assert read_file(path) == original


# ---------------------------------------------------------------------------
# _remove_path
# ---------------------------------------------------------------------------


def test__remove_path__removes_file(tmp_path):
    path = tmp_path / 'README.md'
    path.write_text('readme', encoding='utf-8', newline='')

    _remove_path(path)

    assert not path.exists()


def test__remove_path__removes_directory_recursively(tmp_path):
    directory = tmp_path / '.git'
    nested = directory / 'objects' / 'nested'

    nested.mkdir(parents=True)
    (nested / 'object').write_text('data', encoding='utf-8', newline='')

    _remove_path(directory)

    assert not directory.exists()


def test__remove_path__removes_empty_directory(tmp_path):
    directory = tmp_path / '.github'
    directory.mkdir()

    _remove_path(directory)

    assert not directory.exists()


def test__remove_path__removes_file_symlink(tmp_path):
    target = tmp_path / 'target.txt'
    target.write_text('data', encoding='utf-8', newline='')

    link = tmp_path / 'link.txt'

    try:
        link.symlink_to(target)
    except OSError, NotImplementedError:
        pytest.skip('Symlink creation is unavailable')

    _remove_path(link)

    assert not link.is_symlink()
    assert target.exists()


def test__remove_path__removes_directory_symlink(tmp_path):
    target = tmp_path / 'target'
    target.mkdir()
    (target / 'file.txt').write_text('data', encoding='utf-8', newline='')

    link = tmp_path / 'link'

    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError, NotImplementedError:
        pytest.skip('Symlink creation is unavailable')

    _remove_path(link)

    assert not link.is_symlink()
    assert target.is_dir()
    assert (target / 'file.txt').exists()


def test__remove_path__does_nothing_when_missing(tmp_path):
    path = tmp_path / 'missing'

    _remove_path(path)

    assert not path.exists()


# ---------------------------------------------------------------------------
# LOADOUT_REGEX
# ---------------------------------------------------------------------------

LOADOUT_REGEX_TESTS = [
    ('#include "Loadouts\\Infantry.hpp"', 'Infantry.hpp'),
    ('#include "Loadouts/Infantry.hpp"', 'Infantry.hpp'),
    ('    #include "Loadouts\\Infantry.hpp"', 'Infantry.hpp'),
    ('#include "Loadouts\\Vehicles.hpp"', 'Vehicles.hpp'),
    ('#include "Loadouts\\Nested\\Infantry.hpp"', 'Nested\\Infantry.hpp'),
    ('#include "Loadouts\\Nested/Infantry.hpp"', 'Nested/Infantry.hpp'),
    ('#include "cfg\\Infantry.hpp"', None),
    ('#include "Loadouts\\Infantry.cpp"', None),
    ('// #include "Loadouts\\Infantry.hpp"', None),
    ('#include <Loadouts\\Infantry.hpp>', None),
    ('#include "Loadouts\\Infantry.hpp" // comment', 'Infantry.hpp'),
]


@pytest.mark.parametrize(
    'line,expected',
    LOADOUT_REGEX_TESTS,
)
def test__loadout_regex__matches_expected_include(line, expected):
    result = LOADOUT_REGEX.search(line)

    if expected is None:
        assert result is None
        return

    assert result is not None
    assert result.group('name') == expected
