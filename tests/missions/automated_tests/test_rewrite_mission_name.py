import pytest

from bw.missions.automated_tests.rewrite_mission_name import (
    MISSION_TYPE_REGEX,
    MISSION_VERSION_REGEX,
    does_text_have_type,
    does_text_have_version,
)

VERSION_TESTS = [
    ('', ''),
    ('name_abc', ''),
    ('name_abc_V0', 'V0'),
]

TYPE_TESTS = [
    ('', ''),
    ('name_co_mission', 'co'),
    ('name_co12_mission', 'co12'),
    ('name_Co12_mission', 'Co12'),
    ('name_cO12_mission', 'cO12'),
    ('name_CO12_mission', 'CO12'),
    ('name_COOP_mission', 'COOP'),
    ('name_COOP12_mission', 'COOP12'),
    ('name_cOOP12_mission', 'cOOP12'),
    ('name_CoOP12_mission', 'CoOP12'),
    ('name_coOP12_mission', 'coOP12'),
    ('name_COoP12_mission', 'COoP12'),
    ('name_cOoP12_mission', 'cOoP12'),
    ('name_CooP12_mission', 'CooP12'),
    ('name_cooP12_mission', 'cooP12'),
    ('name_COOp12_mission', 'COOp12'),
    ('name_cOOp12_mission', 'cOOp12'),
    ('name_CoOp12_mission', 'CoOp12'),
    ('name_coOp12_mission', 'coOp12'),
    ('name_COop12_mission', 'COop12'),
    ('name_cOop12_mission', 'cOop12'),
    ('name_coop12_mission', 'coop12'),
    ('name_TVT_mission', 'TVT'),
    ('name_TVT12_mission', 'TVT12'),
    ('name_tVT12_mission', 'tVT12'),
    ('name_TvT12_mission', 'TvT12'),
    ('name_tvT12_mission', 'tvT12'),
    ('name_TVt12_mission', 'TVt12'),
    ('name_tVt12_mission', 'tVt12'),
    ('name_Tvt12_mission', 'Tvt12'),
    ('name_tvt12_mission', 'tvt12'),
    ('name_FOF_mission', 'FOF'),
    ('name_FOF12_mission', 'FOF12'),
    ('name_fOF12_mission', 'fOF12'),
    ('name_FoF12_mission', 'FoF12'),
    ('name_foF12_mission', 'foF12'),
    ('name_FOf12_mission', 'FOf12'),
    ('name_fOf12_mission', 'fOf12'),
    ('name_Fof12_mission', 'Fof12'),
    ('name_fof12_mission', 'fof12'),
    ('name_AH_mission', 'AH'),
    ('name_AH12_mission', 'AH12'),
    ('name_aH12_mission', 'aH12'),
    ('name_Ah12_mission', 'Ah12'),
    ('name_ah12_mission', 'ah12'),
    ('name_LC_mission', 'LC'),
    ('name_LC12_mission', 'LC12'),
    ('name_lC12_mission', 'lC12'),
    ('name_Lc12_mission', 'Lc12'),
    ('name_lc12_mission', 'lc12'),
]


@pytest.mark.parametrize(
    'mission_name,expected_version',
    VERSION_TESTS,
)
def test__mission_version_regex__finds_version(mission_name, expected_version):
    result = MISSION_VERSION_REGEX.search(mission_name)
    if len(expected_version) == 0:
        assert result == None
        return

    assert result != None
    group = result.group(0)
    assert group == expected_version


@pytest.mark.parametrize(
    'mission_name,expected_version',
    VERSION_TESTS,
)
def test__does_text_have_version(mission_name, expected_version):
    assert does_text_have_version(mission_name) == (expected_version != '')


@pytest.mark.parametrize(
    'mission_name,expected_type',
    TYPE_TESTS,
)
def test__mission_type_regex__finds_type(mission_name, expected_type):
    result = MISSION_TYPE_REGEX.search(mission_name)
    if len(expected_type) == 0:
        assert result == None
        return

    assert result != None
    group = result.group(0)
    assert group == expected_type


@pytest.mark.parametrize(
    'mission_name,expected_type',
    TYPE_TESTS,
)
def test__does_text_have_type(mission_name, expected_type):
    assert does_text_have_type(mission_name) == (expected_type != '')
