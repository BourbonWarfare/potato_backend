# ruff: noqa: F401, F811

from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import datetime, timedelta
from time import monotonic, sleep
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from alembic.config import Config
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import DBAPIError

from alembic import command
from bw.auth.group import GroupStore
from bw.auth.permissions import Permissions
from bw.auth.roles import Roles
from bw.auth.session import SessionStore
from bw.missions.api import MissionsApi, uuid_from_name_and_map
from bw.missions.helpers.locking import lock_mission_writes
from bw.missions.missions import MissionHistoryStore, MissionStore
from bw.missions.status import MissionStatus
from bw.models.auth import BotUser, Role, User
from bw.models.missions import Iteration, IterationTests, Mission, MissionMerge, MissionType, PassedMission, PlayedMission
from bw.models.session import Session
from bw.server_ops.arma.server import SERVER_MAP
from bw.session.api import SessionApi
from bw.session.orbat import Orbat
from bw.settings import GLOBAL_CONFIGURATION
from bw.state import State
from bw.web_event import MissionMergedEvent, MissionUploadEvent
from bw.web_event.session import MissionEndedEvent, SafeStartOffEvent
from integrations.fixtures import test_app
from integrations.missions.fixtures import db_mission_type_1, db_user_1, db_user_2, fake_mission

BASE = '/api/v1/missions'
DATE = datetime.fromisoformat('2025-01-01T00:00:00')


@pytest.fixture
def seed(state, db_user_1, db_mission_type_1):
    def create(title, **kwargs):
        values = {
            'server': 'main',
            'author': db_user_1.id,
            'author_name': 'A & B',
            'title': title,
            'map': 'Altis',
            'mission_type': db_mission_type_1.id,
            'special_flags': {},
            'creation_date': DATE,
        }
        mission = Mission(**(values | kwargs))
        with state.Session.begin() as db:
            db.add(mission)
            db.flush()
            db.refresh(mission)
            db.expunge(mission)
        return mission

    return create


def iteration(state, mission, number, day, *, filename='Shared_v1.Altis', archived=False):
    row = Iteration(
        mission_id=mission.id,
        file_name=filename,
        iteration=number,
        upload_date=DATE + timedelta(days=day),
        min_player_count=1,
        max_player_count=20,
        desired_player_count=10,
        mission_length=30,
        safe_start_length=7,
        bwmf_version='1.2',
        changelog='changes',
        archived=archived,
    )
    with state.Session.begin() as db:
        db.add(row)
        db.flush()
        db.expunge(row)
    return row


def grant(state, user):
    with state.Session.begin() as db:
        role = Role(name='merger', grants=Roles([Roles.can_merge_mission]).as_csv())
        db.add(role)
        db.flush()
        db.get_one(User, user.id).role = role.id


def auth(state, user):
    token = SessionStore().start_user_session(state, user)['session_token']
    return {'Authorization': f'Bearer {token}'}


def payload(*sources, server='main'):
    return {'server': server, 'source_mission_uuids': [str(getattr(source, 'uuid', source)) for source in sources]}


def listen(event_type):
    events = []
    State.broker.subscribe(event_type, events.append)
    return events


def arma_session(state):
    with state.Session.begin() as db:
        row = Session()
        db.add(row)
        db.flush()
        db.expunge(row)
        return row


@pytest.mark.asyncio
@pytest.mark.parametrize('reverse', [False, True])
async def test__merge__keeps_history_and_uses_selected_primary(
    state, seed, db_user_1, db_user_2, test_app, reverse, monkeypatch, tmp_path
):
    monkeypatch.setitem(SERVER_MAP, 'main', SimpleNamespace(mission_path=lambda: tmp_path))
    a = seed('Alpha & Bravo', special_flags={'night': True}, creation_date=DATE + timedelta(days=1))
    b = seed('Alpha - Bravo', map='Malden', author_name='Other display author')
    unaffected = seed('Unrelated')
    i1 = iteration(state, a, 2, 1, archived=True)
    i2 = iteration(state, b, 1, 0)
    i3 = iteration(state, b, 2, 1)
    arma = arma_session(state)
    with state.Session.begin() as db:
        db.add(PlayedMission(session_id=arma.id, mission_id=a.id, iteration_id=i1.id, orbat={}))
        db.add(PassedMission(mission_id=b.id, iteration_id=i2.id))
        db.execute(text("INSERT INTO iteration_tests VALUES (:id, 'sample', 'PASSED', '{}'::json)"), {'id': i1.id})
    headers, reviewer = auth(state, db_user_1), auth(state, db_user_2)
    permission = GroupStore().create_permission(state, 'testers', Permissions([Permissions.can_test_mission]))
    group = GroupStore().create_group(state, 'testers', permission.name)
    for user in (db_user_1, db_user_2):
        GroupStore().assign_user_to_group(state, user, group)
    review = await test_app.post(
        f'{BASE}/iteration/{i1.uuid}/test', headers=reviewer, json={'status': 'Passed', 'notes': {'briefing': 'ok'}}
    )
    assert review.status_code == 200
    result_uuid = (await review.get_json())['result_uuid']
    assert (await test_app.post(f'{BASE}/reviews/{result_uuid}/cosign', headers=headers)).status_code == 201
    reviews_url = f'{BASE}/iteration/{i1.uuid}/reviews'
    reviews = await (await test_app.get(reviews_url, headers=headers)).get_json()
    pbo = tmp_path / 'Shared_v1.Altis.pbo'
    pbo.write_bytes(b'unchanged')
    primary, secondary = (b, a) if reverse else (a, b)
    events = listen(MissionMergedEvent)
    uploads = listen(MissionUploadEvent)

    def verify_commit(event):
        with state.Session.begin() as db:
            canonical = db.scalar(select(Mission).where(Mission.uuid == event.mission_uuid))
            assert canonical.status == MissionStatus.ACTIVE
            assert len(list(db.scalars(select(MissionMerge).where(MissionMerge.destination_mission_id == canonical.id)))) == 2
        lineage = MissionsApi().merge_lineage(state, 'main', primary.uuid)
        assert lineage['mission_uuid'] == str(event.mission_uuid)

    State.broker.subscribe(MissionMergedEvent, verify_commit)
    response = await test_app.post(f'{BASE}/merge', headers=headers, json=payload(primary, secondary))
    assert response.status_code == 201
    data = await response.get_json()
    canonical = UUID(data['mission_uuid'])
    assert data == {
        'server': 'main',
        'mission_uuid': str(canonical),
        'primary_mission_uuid': str(primary.uuid),
        'source_mission_uuids': [str(primary.uuid), str(secondary.uuid)],
        'iteration_count': 3,
        'iterations': [
            {
                'iteration_uuid': str(row.uuid),
                'source_mission_uuid': str(source.uuid),
                'old_iteration': row.iteration,
                'new_iteration': n,
            }
            for n, (row, source) in enumerate(((i2, b), (i1, a), (i3, b)), 1)
        ],
    }
    assert canonical not in {a.uuid, b.uuid}
    assert [event.data() for event in events] == [
        {
            'server': 'main',
            'mission_uuid': canonical,
            'primary_mission_uuid': primary.uuid,
            'source_mission_uuids': [primary.uuid, secondary.uuid],
        }
    ]
    assert events[0].encode().startswith(b'event: mission:merged\ndata: ')
    assert not uploads
    for source in (a, b):
        info = await test_app.get(f'{BASE}/mission/{source.uuid}?server=main', headers=headers)
        assert info.status_code == 200
        body = await info.get_json()
        assert (body['uuid'], body['title'], body['map'], body['creation_date']) == (
            str(canonical),
            primary.title,
            primary.map,
            DATE.isoformat(),
        )
        assert [row.uuid for row in MissionsApi().iterations_for_mission(state, source.uuid, server='main')] == [
            i2.uuid,
            i1.uuid,
            i3.uuid,
        ]
    assert await (await test_app.get(reviews_url, headers=headers)).get_json() == reviews
    assert list(tmp_path.iterdir()) == [pbo]
    assert pbo.read_bytes() == b'unchanged'
    store = MissionStore()
    assert store.mission_count(state) == 2
    assert {row.uuid for row, _, _ in store.get_missions_by_page(state, 1, 10)} == {canonical, unaffected.uuid}
    with state.Session.begin() as db:
        dest = db.scalar(select(Mission).where(Mission.uuid == canonical))
        assert dest.id not in {a.id, b.id}
        assert (dest.author, dest.author_name, dest.mission_type, dest.special_flags) == (
            primary.author,
            primary.author_name,
            primary.mission_type,
            primary.special_flags,
        )
        for source in (a, b):
            row = db.get_one(Mission, source.id)
            assert row.status == MissionStatus.MERGED
            assert (row.uuid, row.title, row.map, row.author, row.author_name, row.creation_date, row.special_flags) == (
                source.uuid,
                source.title,
                source.map,
                source.author,
                source.author_name,
                source.creation_date,
                source.special_flags,
            )
            link = db.get_one(MissionMerge, source.id)
            assert (link.destination_mission_id, link.is_primary) == (dest.id, source.id == primary.id)
        for n, before in enumerate((i2, i1, i3), 1):
            after = db.get_one(Iteration, before.id)
            assert (after.mission_id, after.iteration) == (dest.id, n)
            assert all(
                getattr(after, col.name) == getattr(before, col.name)
                for col in Iteration.__table__.columns
                if col.name not in {'mission_id', 'iteration'}
            )
        assert db.scalar(select(IterationTests.iteration)) == i1.id
        assert db.execute(select(PlayedMission.mission_id, PlayedMission.iteration_id)).one() == (dest.id, i1.id)
        assert db.execute(select(PassedMission.mission_id, PassedMission.iteration_id)).one() == (dest.id, i2.id)


@pytest.mark.asyncio
async def test__merge__authorization_and_validation_precede_writes(state, seed, db_user_1, db_user_2, test_app, monkeypatch):
    monkeypatch.setitem(SERVER_MAP, 'main', object())
    monkeypatch.setitem(SERVER_MAP, 'testing', object())
    a, b, other = seed('A'), seed('B'), seed('Other', author=db_user_2.id)
    owner, outsider = auth(state, db_user_1), auth(state, db_user_2)
    missing = uuid4()
    events = listen(MissionMergedEvent)
    permission = GroupStore().create_permission(
        state, 'group only', Permissions([Permissions.can_upload_mission, 'group:can_merge_mission'])
    )
    GroupStore().assign_user_to_group(state, db_user_2, GroupStore().create_group(state, 'group only', permission.name))

    async def check(status, headers, body):
        response = await test_app.post(f'{BASE}/merge', headers=headers, json=body)
        assert response.status_code == status
        assert response.mimetype == 'text/plain'
        assert await response.get_data(as_text=True)

    await check(401, {}, payload(a, b))
    await check(401, {'Authorization': 'Bearer invalid'}, payload(a, b))
    async with test_app.session_transaction() as cookie:
        cookie['session'] = owner['Authorization'].split()[1]
    await check(401, {}, payload(a, b))
    await check(403, outsider, payload(a, b))  # Cookie identity must not override Bearer.
    await check(403, outsider, payload(a, missing))
    await check(403, outsider, payload(other, a, missing))
    await check(403, owner, payload(a, b, server='testing'))
    await check(404, owner, payload(a, missing))
    for body in [
        [],
        payload(a),
        payload(a, a),
        payload(a, 'invalid'),
        payload(a, 1),
        payload(a, b, server='unknown'),
        payload(*[uuid4() for _ in range(11)]),
        payload(a, b) | {'session_user': db_user_1.id},
    ]:
        await check(400, owner, body)
    malformed = await test_app.post(f'{BASE}/merge', headers=owner | {'Content-Type': 'application/json'}, data='{"bad":')
    assert malformed.status_code == 400
    assert malformed.mimetype == 'text/plain'
    grant(state, db_user_2)
    await check(404, outsider, payload(missing, uuid4()))
    await check(409, outsider, payload(a, other))
    unknown = seed('Unknown author', author=None)
    await check(409, outsider, payload(a, unknown))
    with state.Session.begin() as db:
        kind = MissionType(name='Different type', numeric_tag=77)
        db.add(kind)
        db.flush()
        kind_id = kind.id
    different_type = seed('Different type', mission_type=kind_id)
    abandoned = seed('Abandoned', status=MissionStatus.ABANDONED)
    await check(409, outsider, payload(a, different_type))
    await check(409, outsider, payload(a, abandoned))
    assert not events
    with state.Session.begin() as db:
        assert not list(db.scalars(select(MissionMerge)))
        assert db.scalar(select(func.count()).select_from(Mission)) == 6
        assert db.scalar(select(func.count()).select_from(Mission).where(Mission.status == MissionStatus.ACTIVE)) == 5
    merged = await test_app.post(f'{BASE}/merge', headers=outsider, json=payload(a, b))
    assert merged.status_code == 201
    assert (await merged.get_json())['iteration_count'] == 0
    assert MissionStore().mission_with_uuid_in_server(state, a.uuid, 'main').author == db_user_1.id
    await check(409, owner, payload(a, b))
    assert len(events) == 1
    with state.Session.begin() as db:
        db.add(BotUser(user_id=db_user_2.id, bot_token='test-service'))
    token = SessionStore().start_api_session(state, db_user_2)['session_token']
    service = {'Authorization': f'Bearer {token}'}
    await check(403, service, payload(other, missing))
    lineage = await test_app.get(f'{BASE}/mission/{a.uuid}/merge-lineage?server=main', headers=service)
    assert lineage.status_code == 200
    assert (await lineage.get_json())['mission_uuid'] == (await merged.get_json())['mission_uuid']
    assert len(events) == 1


@pytest.mark.asyncio
async def test__merge_candidates__ranks_and_scopes_titles(state, seed, db_user_1, db_user_2, test_app, monkeypatch):
    monkeypatch.setitem(SERVER_MAP, 'main', object())
    first, sibling, duplicate, prefix = [seed(title) for title in ('Base', 'Night Raid', 'Night Raid', 'Night Raid Again')]
    seed('Night Raid', server='testing')
    seed('Night Raid', status=MissionStatus.ABANDONED)
    seed('Night Raid', author=db_user_2.id)
    authorless = seed('No uploader', author=None)
    with state.Session.begin() as db:
        kind = MissionType(name='Other', numeric_tag=88)
        db.add(kind)
        db.flush()
        kind_id = kind.id
    different = seed('Night Raid', mission_type=kind_id)
    retired, retired_too = seed('Night Raid'), seed('Night Raid')
    owner, outsider = auth(state, db_user_1), auth(state, db_user_2)
    assert (await test_app.post(f'{BASE}/merge', headers=owner, json=payload(retired, retired_too))).status_code == 201
    filler = [seed(f'Unrelated {i}', creation_date=DATE + timedelta(days=i + 1)) for i in range(26)]

    async def search(headers, status=200, **query):
        response = await test_app.get(f'{BASE}/merge-candidates', headers=headers, query_string={'server': 'main'} | query)
        assert response.status_code == status
        if status == 200:
            return (await response.get_json())['missions']

    recent = await search(owner)
    assert [row['mission_uuid'] for row in recent] == [str(row.uuid) for row in reversed(filler[1:])]
    await search(outsider, 403, first_mission_uuid=str(first.uuid))
    grant(state, db_user_2)
    assert len(await search(outsider)) == 1  # First-argument search remains scoped to the caller.
    assert not await search(outsider, first_mission_uuid=str(authorless.uuid))
    await search(owner, 404, first_mission_uuid=str(retired.uuid))
    for query in ('NIGHT RAID', 'nigt raid'):
        results = await search(outsider, q=query, first_mission_uuid=str(first.uuid))
        assert results[0] == {'mission_uuid': str(sibling.uuid), 'title': sibling.title, 'creation_date': DATE.isoformat()}
        ids = [row['mission_uuid'] for row in results]
        assert ids[:2] == [str(sibling.uuid), str(duplicate.uuid)]
        assert str(prefix.uuid) in ids
        assert not {str(row.uuid) for row in (first, different, retired, retired_too)}.intersection(ids)


@pytest.mark.asyncio
async def test__merge_aliases__follow_chains_for_uploads_and_game_reports(
    state, seed, db_user_1, fake_mission, test_app, monkeypatch, mocker, tmp_path
):
    destination = tmp_path / 'mpmissions'
    destination.mkdir()
    server = SimpleNamespace(server_name=lambda: 'main', mission_path=lambda: destination)
    monkeypatch.setitem(SERVER_MAP, 'main', server)
    monkeypatch.delitem(GLOBAL_CONFIGURATION, 'session_default_server', raising=False)
    monkeypatch.setitem(GLOBAL_CONFIGURATION, 'session_playercount_cutoff', '0')
    a = seed('Raider', uuid=uuid_from_name_and_map('Raider', 'Altis'))
    b = seed('Raiders', uuid=uuid_from_name_and_map('Raiders', 'Malden'), map='Malden')
    c = seed('Another')
    other = seed('Testing Raider', uuid=a.uuid, server='testing')
    main_i = iteration(state, a, 1, 0, filename='Raider_v1.Altis')
    other_i = iteration(state, other, 1, 0, filename='Raider_v1.Altis')
    headers = auth(state, db_user_1)
    mocker.patch('bw.missions.api.MissionLoader.load_pbo_from_directory', return_value=fake_mission)
    uploads, safe, ended = listen(MissionUploadEvent), listen(SafeStartOffEvent), listen(MissionEndedEvent)

    async def merge(*sources):
        response = await test_app.post(f'{BASE}/merge', headers=headers, json=payload(*sources))
        assert response.status_code == 201
        return UUID((await response.get_json())['mission_uuid'])

    async def upload(name, map_name):
        fake_mission.source_name = name
        source = tmp_path / f'{name}.{map_name}.pbo'
        source.write_bytes(b'test pbo')
        result = await MissionsApi().upload_mission(state, server, db_user_1, source, {})
        assert result.status_code == 201
        assert (destination / source.name).read_bytes() == b'test pbo'
        return result['iteration_number']

    async def report(name='Raider_v1', map_name='Altis', expected=201):
        orbat = Orbat([])
        assert (await SessionApi().safe_start_ended(arma.uuid, name, map_name, orbat)).status_code == expected
        assert (await SessionApi().finish_mission(arma.uuid, name, map_name, orbat, orbat)).status_code == expected
        return (safe[-1].mission, safe[-1].iteration), (ended[-1].mission, ended[-1].iteration)

    arma = arma_session(state)
    try:
        before = await merge(a, b)
        assert await upload('Raider_v2', 'Altis') == 2
        assert await upload('Raiders_v2', 'Malden') == 3
        assert [event.mission for event in uploads] == [before, before]
        final = await merge(c, before)
        assert await upload('Raider_v3', 'Altis') == 4
        assert await upload('Raiders_v3', 'Malden') == 5
        assert [event.mission for event in uploads[-2:]] == [final, final]
        assert await upload('Raiderz_v1', 'Altis') == 1
        assert uploads[-1].mission == uuid_from_name_and_map('Raiderz', 'Altis')
        assert (await test_app.get(f'{BASE}/mission/{a.uuid}', headers=headers)).status_code == 409
        assert (await test_app.get(f'/missions/{a.uuid}?server=main', headers=headers)).status_code == 200
        for old in (a.uuid, b.uuid, before, final):
            response = await test_app.get(f'{BASE}/mission/{old}/merge-lineage?server=main', headers=headers)
            assert response.status_code == 200
            body = await response.get_json()
            assert body['mission_uuid'] == str(final)
            assert body['primary_mission_uuid'] == str(c.uuid)
            assert set(body['retired_mission_uuids']) == {str(uuid) for uuid in (a.uuid, b.uuid, c.uuid, before)}
        other_lineage = await test_app.get(f'{BASE}/mission/{a.uuid}/merge-lineage?server=testing', headers=headers)
        assert await other_lineage.get_json() == {
            'server': 'testing',
            'mission_uuid': str(other.uuid),
            'primary_mission_uuid': None,
            'retired_mission_uuids': [],
        }
        missing = await test_app.get(f'{BASE}/mission/{b.uuid}/merge-lineage?server=testing', headers=headers)
        assert missing.status_code == 404
        assert await report() == ((final, main_i.uuid),) * 2
        malden_i = uploads[-2].iteration
        assert await report('Raiders_v3', 'Malden') == ((final, malden_i),) * 2
        monkeypatch.setitem(GLOBAL_CONFIGURATION, 'session_default_server', 'testing')
        assert await report() == ((other.uuid, other_i.uuid),) * 2
        await report('Raiders_v3', 'Malden', expected=404)  # No fallback to main.
        await report('Raider_v3', expected=404)  # The alias exists here, but its iteration does not.
        monkeypatch.setitem(GLOBAL_CONFIGURATION, 'session_default_server', 'main')
        iteration(state, MissionStore().mission_with_uuid_in_server(state, a.uuid, 'main'), 6, 0, filename=main_i.file_name)
        assert await report(expected=409) == ((final, UUID(int=0)),) * 2
        with state.Session.begin() as db:
            first_dest = db.scalar(select(Mission.id).where(Mission.uuid == before))
            final_id = db.scalar(select(Mission.id).where(Mission.uuid == final))
            assert all(db.get_one(MissionMerge, row.id).destination_mission_id == first_dest for row in (a, b))
            assert db.execute(select(PlayedMission.mission_id, PlayedMission.iteration_id).order_by(PlayedMission.id)).all() == [
                (final_id, main_i.id),
                (final_id, db.scalar(select(Iteration.id).where(Iteration.uuid == malden_i))),
                (other.id, other_i.id),
            ]
    finally:
        # Older migrations require UUIDs to be globally unique on downgrade.
        with state.Session.begin() as db:
            db.execute(delete(PlayedMission).where(PlayedMission.mission_id == other.id))
            db.execute(delete(Iteration).where(Iteration.mission_id == other.id))
            db.execute(delete(Mission).where(Mission.id == other.id))


@pytest.mark.asyncio
async def test__merge__failed_write_rolls_back(state, seed, db_user_1, test_app, monkeypatch):
    monkeypatch.setitem(SERVER_MAP, 'main', object())
    a, b = seed('A'), seed('B')
    first, second = iteration(state, a, 3, 0), iteration(state, b, 7, 0)
    with state.Session.begin() as db:
        # Fail the merge-link insert after the parent and iteration/history statements have run.
        db.execute(text('ALTER TABLE mission_merges ADD CHECK (NOT is_primary)'))
        db.add(PassedMission(mission_id=b.id, iteration_id=second.id))
    events = listen(MissionMergedEvent)
    response = await test_app.post(f'{BASE}/merge', headers=auth(state, db_user_1), json=payload(a, b))
    assert response.status_code == 500
    assert not events
    with state.Session.begin() as db:
        assert db.execute(select(Mission.id, Mission.status).order_by(Mission.id)).all() == [
            (a.id, MissionStatus.ACTIVE),
            (b.id, MissionStatus.ACTIVE),
        ]
        assert not list(db.scalars(select(MissionMerge)))
        assert db.execute(select(Iteration.id, Iteration.mission_id, Iteration.iteration).order_by(Iteration.id)).all() == [
            (first.id, a.id, 3),
            (second.id, b.id, 7),
        ]
        assert db.execute(select(PassedMission.mission_id, PassedMission.iteration_id)).one() == (b.id, second.id)


def test__mission_merge_migration__defaults_and_constraints(state, session, seed):
    a, b, c = seed('A'), seed('B'), seed('C')
    row = iteration(state, a, 1, 0)
    with state.Session.begin() as db:
        db.add(Role(name='existing', grants=Roles([Roles.can_manage_session]).as_csv()))
        db.add(PassedMission(mission_id=a.id, iteration_id=row.id))
    config = Config(toml_file='./pyproject.toml')
    config.attributes['connection'] = session
    command.downgrade(config, '2ddec46f823d')
    with state.Session.begin() as db:
        assert db.scalar(text("SELECT to_regtype('mission_status')")) is None
    command.upgrade(config, 'head')
    d = seed('New')
    with state.Session.begin() as db:
        assert db.scalar(text('SELECT pg_typeof(status)::text FROM missions LIMIT 1')) == 'mission_status'
        assert db.scalar(text('SELECT enum_range(NULL::mission_status)::text[]')) == ['active', 'merged', 'abandoned']
        assert set(db.scalars(select(Mission.status))) == {MissionStatus.ACTIVE}
        assert not db.scalar(select(Role)).into_roles().has(Roles.can_merge_mission)
        assert db.execute(select(PassedMission.mission_id, PassedMission.iteration_id)).one() == (a.id, row.id)
        db.get_one(Mission, d.id).status = MissionStatus.ABANDONED
        db.add(MissionMerge(source_mission_id=a.id, destination_mission_id=b.id, is_primary=True))
    with state.Session.begin() as db:
        assert db.get_one(Mission, d.id).status == MissionStatus.ABANDONED
    for source, dest, primary, sqlstate in (
        (c.id, c.id, False, '23514'),
        (a.id, c.id, False, '23505'),
        (c.id, b.id, True, '23505'),
        (999, b.id, False, '23503'),
        (c.id, 999, False, '23503'),
    ):
        with pytest.raises(DBAPIError) as err, state.Session.begin() as db:
            db.add(MissionMerge(source_mission_id=source, destination_mission_id=dest, is_primary=primary))
        assert err.value.orig.args[0]['C'] == sqlstate
    with state.Session.begin() as db:
        assert db.scalar(select(func.count()).select_from(MissionMerge)) == 1
        db.add(MissionMerge(source_mission_id=c.id, destination_mission_id=b.id, is_primary=False))
    for mission in (c, b):
        with pytest.raises(DBAPIError) as err, state.Session.begin() as db:
            db.execute(delete(Mission).where(Mission.id == mission.id))
        assert err.value.orig.args[0]['C'] == '23001'
    # A known but invalid mapping is not treated as a new name or silently followed.
    assert MissionsApi().merge_lineage(state, 'main', a.uuid).status_code == 409
    assert MissionsApi().merge_lineage(state, 'main', d.uuid).status_code == 409
    with state.Session.begin() as db:
        for mission in (a, b):
            db.get_one(Mission, mission.id).status = MissionStatus.MERGED
        db.add(MissionMerge(source_mission_id=b.id, destination_mission_id=a.id, is_primary=True))
    assert MissionsApi().merge_lineage(state, 'main', a.uuid).status_code == 409


@pytest.mark.parametrize('rollback', [False, True])
def test__lock_mission_writes__ends_transaction_and_releases_lock(state, seed, rollback):
    mission = seed('Original')
    advisory_lock = text("SELECT EXISTS (SELECT 1 FROM pg_locks WHERE locktype = 'advisory' AND pid = :pid AND granted)")
    expected = pytest.raises(RuntimeError, match='abort write') if rollback else nullcontext()
    with state.Session.begin() as observer:
        with expected, lock_mission_writes(state.Session, 'main') as writer:
            pid = writer.scalar(select(func.pg_backend_pid()))
            row = writer.get_one(Mission, mission.id)
            row.title = 'Updated'
            writer.flush()
            assert observer.scalar(advisory_lock, {'pid': pid})
            assert observer.scalar(select(Mission.title).where(Mission.id == mission.id)) == 'Original'
            if rollback:
                raise RuntimeError('abort write')
        assert not observer.scalar(advisory_lock, {'pid': pid})
        assert observer.scalar(select(Mission.title).where(Mission.id == mission.id)) == ('Original' if rollback else 'Updated')


@pytest.mark.parametrize('competitor', ['merge', 'append', 'history'])
def test__merge__serializes_with_other_writers(state, seed, db_user_1, competitor):
    a, b, c = seed('A'), seed('B'), seed('C')
    row = iteration(state, a, 1, 0)
    arma = arma_session(state)
    api = MissionsApi()

    def compete():
        if competitor == 'merge':
            return api.merge_missions(state, db_user_1, 'main', [a.uuid, c.uuid])
        if competitor == 'append':
            return MissionStore().add_iteration(state, 'main', a.uuid, 'New_v2.Altis', 1, 5, 10, 5, 30, '1', {})
        return MissionHistoryStore().add_played_mission(state, 'main', a.uuid, row.file_name, arma, Orbat([]))

    with ThreadPoolExecutor(max_workers=2) as workers:
        with lock_mission_writes(state.Session, 'main') as blocker:
            merge_future = workers.submit(api.merge_missions, state, db_user_1, 'main', [a.uuid, b.uuid])
            other_future = workers.submit(compete)
            # Both independent transactions must wait on the shared PostgreSQL lock.
            deadline = monotonic() + 5
            while True:
                waiting = blocker.scalar(
                    text("""SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted
                    AND database = (SELECT oid FROM pg_database WHERE datname = current_database())""")
                )
                if waiting == 2:
                    break
                assert monotonic() < deadline, 'both writers did not wait for the mission lock'
                sleep(0.02)
        merged, other = merge_future.result(timeout=5), other_future.result(timeout=5)

    canonical = MissionStore().mission_with_uuid_in_server(state, a.uuid, 'main')
    if competitor == 'merge':
        assert sorted((merged.status_code, other.status_code)) == [201, 409]
        assert MissionStore().mission_count(state) == 2
    else:
        assert merged.status_code == 201
        assert canonical.uuid == UUID(merged['mission_uuid'])
    with state.Session.begin() as db:
        iterations = db.execute(
            select(Iteration.uuid, Iteration.mission_id, Iteration.iteration).order_by(Iteration.iteration)
        ).all()
        assert iterations[0] == (row.uuid, canonical.id, 1)
        if competitor == 'append':
            assert iterations == [(row.uuid, canonical.id, 1), (other[1].uuid, canonical.id, 2)]
        else:
            assert len(iterations) == 1
        if competitor == 'history':
            assert db.execute(select(PlayedMission.mission_id, PlayedMission.iteration_id)).one() == (canonical.id, row.id)
