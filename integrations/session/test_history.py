# ruff: noqa: F401, F811

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from bw.missions.category import MissionCategory
from bw.missions.missions import MissionHistoryStore, MissionTypeStore
from bw.models.missions import Iteration, Mission, MissionType
from bw.models.session import Session
from bw.session.history import PAGE_SIZE, SessionHistoryStore, orbat_by_side
from bw.session.orbat import Group, Individual, Orbat
from integrations.auth.fixtures import db_session_1, db_user_1, token_1
from integrations.fixtures import test_app


def create_session(state, day, *, finished=True):
    start = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(days=day)
    with state.Session.begin() as db:
        row = Session(start_date=start, finish_date=start + timedelta(hours=3) if finished else None)
        db.add(row)
        db.flush()
        db.expunge(row)
        return row


def make_orbat(count, group='Alpha'):
    return Orbat([Group(group, 'WEST', 'p0', [Individual(f'p{i}', f'Player {i}', True, 0, f'id-{i}') for i in range(count)])])


@pytest.fixture
def play(state):
    with state.Session.begin() as db:
        missions = {}
        for tag, category in ((1, MissionCategory.TVT), (2, MissionCategory.COOP)):
            kind = MissionType(name=f'Type {tag}', numeric_tag=tag, category=category)
            db.add(kind)
            db.flush()
            mission = Mission(
                server='main', author_name='Tester', title=f'Mission {tag}', map='Altis', mission_type=kind.id, special_flags={}
            )
            db.add(mission)
            db.flush()
            iteration = Iteration(
                mission_id=mission.id,
                file_name=f'mission{tag}.Altis',
                min_player_count=1,
                max_player_count=100,
                desired_player_count=40,
                mission_length=60,
                bwmf_version='1',
                iteration=1,
                changelog='',
            )
            db.add(iteration)
            db.flush()
            db.expunge(mission)
            db.expunge(iteration)
            missions[tag] = mission, iteration

    def record(session, count, *, tag=2, final=None):
        mission, iteration = missions[tag]
        return MissionHistoryStore().add_played_mission(
            state, mission.server, mission.uuid, iteration.file_name, session, make_orbat(count), final
        )

    return record


def test__page__paginates_finished_sessions_without_overlap(state):
    sessions = [create_session(state, day) for day in range(PAGE_SIZE + 1)]
    create_session(state, PAGE_SIZE + 1, finished=False)
    store = SessionHistoryStore()

    first = store.page(state, 1)
    second = store.page(state, 2)

    assert first['has_more'] and not second['has_more']
    assert [row['id'] for row in first['sessions'] + second['sessions']] == [str(s.uuid) for s in reversed(sessions)]


@pytest.mark.asyncio
async def test__sessions__shows_public_summaries_but_requires_login_to_view_rosters(state, play, test_app):
    played = create_session(state, 1)
    play(played, 2, tag=1, final=make_orbat(6))
    play(played, 3, tag=2)
    empty = create_session(state, 2)

    empty_summary, played_summary = SessionHistoryStore().page(state, 1)['sessions']
    assert empty_summary['id'] == str(empty.uuid)
    assert empty_summary['observed_peak_players'] is None
    assert empty_summary['mission_titles'] == []
    assert played_summary['observed_peak_players'] == 6
    assert played_summary['mission_titles'] == ['Mission 1', 'Mission 2']
    assert 'orbat' not in played_summary

    assert (await test_app.get('/sessions/')).status_code == 200
    assert (await test_app.get('/api/v1/session/history')).status_code == 401
    response = await test_app.get(f'/sessions/{played.uuid}')
    assert response.status_code == 303
    assert response.headers['Location'] == '/auth/login'


def test__orbat_by_side__keeps_squads_together_in_discord_side_order():
    west_a = {'side': 'WEST', 'name': 'Alpha', 'members': ['Alice']}
    east_a = {'side': 'EAST', 'name': 'Alpha', 'members': ['Bob']}
    west_b = {'side': 'WEST', 'name': 'Bravo', 'members': ['Charlie']}
    spectators = {'side': 'LOGIC', 'name': 'Observers', 'members': ['Dana']}

    assert orbat_by_side([east_a, spectators, west_a, west_b]) == [
        ('BluFor', [west_a, west_b]),
        ('OpFor', [east_a]),
        ('Spectators', [spectators]),
    ]


@pytest.mark.asyncio
async def test__history_detail__exposes_both_snapshots_and_combines_the_session_roster(
    state, play, test_app, db_session_1, token_1
):
    session = create_session(state, 1)
    play(session, 2, final=make_orbat(3, 'Bravo'))
    play(session, 1, tag=1)
    headers = {'Authorization': f'Bearer {token_1}'}

    response = await test_app.get(f'/api/v1/session/history/{session.uuid}', headers=headers)
    detail = await response.get_json()

    assert response.status_code == 200
    assert detail['missions'][0]['observed_peak_players'] == 3
    assert detail['missions'][0]['mission_category'] == 'coop'
    assert detail['missions'][0]['starting_orbat'][0]['members'] == ['Player 0', 'Player 1']
    assert detail['missions'][0]['final_orbat'][0]['members'] == ['Player 0', 'Player 1', 'Player 2']
    assert detail['missions'][1]['final_orbat'] is None
    assert detail['orbat'] == [
        {'side': 'WEST', 'name': 'Alpha', 'members': ['Player 0']},
        {'side': 'WEST', 'name': 'Bravo', 'members': ['Player 1', 'Player 2']},
    ]
    assert (await test_app.get(f'/sessions/{session.uuid}', headers=headers)).status_code == 200
    assert (await test_app.get(f'/api/v1/session/history/{uuid4()}', headers=headers)).status_code == 404
    assert (await test_app.get(f'/api/v1/session/history/{session.uuid}')).status_code == 401


@pytest.mark.asyncio
async def test__attendance__uses_each_sessions_observed_peak_in_full_anchored_windows(
    state, play, test_app, db_session_1, token_1
):
    sessions = [create_session(state, day, finished=day != 7) for day in range(9)]
    for day, session in enumerate(sessions, start=1):
        play(session, 1, final=make_orbat(day))
        if day % 2 == 0:
            play(session, day + 10, tag=1)
    MissionTypeStore().update_mission_type(state, 'Type 1', new_tag=42)
    headers = {'Authorization': f'Bearer {token_1}'}
    store = SessionHistoryStore()

    assert store.attendance(state, sessions[2].uuid)['attendance']['overall']['averages'] == {'4': None, '8': None}
    response = await test_app.get(f'/api/v1/session/history/{sessions[7].uuid}/attendance', headers=headers)
    assert response.status_code == 200
    result = await response.get_json()
    assert result['finished'] is False
    assert result['attendance'] == {
        'overall': {'observed_peak_players': 18, 'averages': {'4': 11.5, '8': 9.5}},
        'coop': {'observed_peak_players': 8, 'averages': {'4': 6.5, '8': 4.5}},
        'tvt': {'observed_peak_players': 18, 'averages': {'4': 15, '8': None}},
    }


def test__attendance__missing_observations_do_not_count_as_zero_or_skip_a_session(state, play):
    sessions = [create_session(state, day) for day in range(5)]
    for index in (0, 1, 2, 4):
        play(sessions[index], 10)

    results = SessionHistoryStore().attendance(state, sessions[-1].uuid)['attendance']

    assert results['overall']['averages']['4'] is None
    assert results['coop']['averages']['4'] == 10
    assert results['tvt']['observed_peak_players'] is None
