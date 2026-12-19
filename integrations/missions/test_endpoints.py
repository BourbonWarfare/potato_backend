# ruff: noqa: F811, F401

import pytest
from sqlalchemy import insert

from bw.auth.group import GroupStore
from bw.auth.permissions import Permissions
from bw.missions.category import MissionCategory
from bw.missions.missions import MissionTypeStore
from bw.missions.tests import TestStore
from bw.models.auth import Session
from bw.models.missions import Mission
from integrations.fixtures import test_app
from integrations.missions.fixtures import (
    db_iteration_1,
    db_iteration_2,
    db_mission_1,
    db_mission_type_1,
    db_review_1,
    db_test_result_1,
    db_user_1,
    db_user_2,
)


@pytest.fixture(scope='session')
def mission_session_token():
    return 'mission-session-token'


@pytest.fixture(scope='function')
def db_mission_session(state, db_user_2, mission_session_token):
    with state.Session.begin() as session:
        query = insert(Session).values(user_id=db_user_2.id, token=mission_session_token, authenticated=True).returning(Session)
        user_session = session.execute(query).one()[0]
        session.expunge(user_session)
    yield user_session


@pytest.fixture(scope='function')
def db_mission_test_group(state, db_user_2):
    permission = GroupStore().create_permission(state, 'mission testers', Permissions([Permissions.can_test_mission]))
    group = GroupStore().create_group(state, 'mission testers', permission.name)
    GroupStore().assign_user_to_group(state, db_user_2, group)
    yield group


@pytest.fixture
def db_alternate_mission(state, db_mission_1):
    mission_id = db_mission_1.id + 1
    with state.Session.begin() as db:
        db.add(
            Mission(
                id=mission_id,
                uuid=db_mission_1.uuid,
                server='alternate',
                author=db_mission_1.author,
                author_name=db_mission_1.author_name,
                title='Alternate mission',
                map=db_mission_1.map,
                mission_type=db_mission_1.mission_type,
                special_flags={},
            )
        )
    yield
    # The migration fixture downgrades through a schema where UUIDs must be globally unique.
    with state.Session.begin() as db:
        db.delete(db.get_one(Mission, mission_id))


class TestMissionFrontendEndpoints:
    @pytest.mark.asyncio
    async def test__mission_pages__handle_shared_uuids_across_servers(
        self, test_app, db_mission_1, db_alternate_mission, db_iteration_1, db_mission_session, mission_session_token
    ):
        headers = {'Authorization': f'Bearer {mission_session_token}'}
        detail_path = f'/missions/{db_mission_1.uuid}'
        api_path = f'/api/v1/missions/mission/{db_mission_1.uuid}'
        assert (await test_app.get('/api/v1/html/missions/list')).status_code == 200
        assert (await test_app.get(f'{detail_path}?server=main', headers=headers)).status_code == 200
        assert (await test_app.get(f'{detail_path}?server=alternate', headers=headers)).status_code == 200
        assert (await test_app.get(detail_path, headers=headers)).status_code == 409

        response = await test_app.get(f'{api_path}?server=alternate', headers=headers)
        assert response.status_code == 200
        assert (await response.get_json())['server'] == 'alternate'

    @pytest.mark.asyncio
    async def test__mission_list__returns_html_successfully(self, test_app, db_mission_1, db_iteration_1):
        response = await test_app.get('/api/v1/html/missions/list')
        html = await response.get_data(as_text=True)

        assert response.status_code == 200
        assert response.content_type.startswith('text/html')
        assert html

    @pytest.mark.asyncio
    async def test__mission_list__returns_no_content_after_last_page(self, test_app, db_mission_1, db_iteration_1):
        response = await test_app.get('/api/v1/html/missions/list?page=2')

        assert response.status_code == 204
        assert not await response.get_data(as_text=True)

    @pytest.mark.asyncio
    async def test__mission_page__returns_html_successfully(
        self,
        test_app,
        db_mission_session,
        mission_session_token,
        db_mission_1,
        db_iteration_1,
        db_review_1,
        db_test_result_1,
    ):
        response = await test_app.get(
            f'/missions/{db_mission_1.uuid}', headers={'Authorization': f'Bearer {mission_session_token}'}
        )
        html = await response.get_data(as_text=True)

        assert response.status_code == 200
        assert response.content_type.startswith('text/html')
        assert html

    @pytest.mark.asyncio
    async def test__test_iteration_page__returns_html_successfully(
        self, test_app, db_mission_session, mission_session_token, db_mission_1, db_iteration_1
    ):
        response = await test_app.get(
            f'/missions/{db_mission_1.uuid}/iterations/{db_iteration_1.uuid}/test',
            headers={'Authorization': f'Bearer {mission_session_token}'},
        )
        html = await response.get_data(as_text=True)

        assert response.status_code == 200
        assert response.content_type.startswith('text/html')
        assert html

    @pytest.mark.asyncio
    async def test__submit_iteration_test__stores_only_completed_checks(
        self, state, test_app, db_mission_session, mission_session_token, db_mission_test_group, db_mission_1, db_iteration_1
    ):
        response = await test_app.post(
            f'/api/v1/html/missions/{db_mission_1.uuid}/iterations/{db_iteration_1.uuid}/test',
            headers={'Authorization': f'Bearer {mission_session_token}'},
            form={'status': 'Passed', 'briefing_clarity': '', 'slotting_orbat': 'minor_issues', 'notes': 'Slots need labels'},
        )

        assert response.status_code == 302
        (review,) = TestStore().iteration_reviews(state, db_iteration_1)
        assert review.notes == {'slotting_orbat': 'minor_issues', 'notes': 'Slots need labels'}

    @pytest.mark.asyncio
    async def test__submit_iteration_test__requires_a_review_result(
        self, state, test_app, db_mission_session, mission_session_token, db_mission_test_group, db_mission_1, db_iteration_1
    ):
        response = await test_app.post(
            f'/api/v1/html/missions/{db_mission_1.uuid}/iterations/{db_iteration_1.uuid}/test',
            headers={'Authorization': f'Bearer {mission_session_token}'},
            form={'status': ''},
        )

        assert response.status_code == 400
        assert not TestStore().iteration_reviews(state, db_iteration_1)


@pytest.mark.asyncio
async def test__mission_types__returns_saved_categories_after_retagging(
    state, test_app, db_mission_session, mission_session_token
):
    store = MissionTypeStore()
    store.create_mission_type(state, 'Night operation', 2, 25, category=MissionCategory.TVT)
    store.create_mission_type(state, 'Unsorted', 1, 3)
    store.update_mission_type(state, 'Night operation', new_tag=42)

    response = await test_app.get('/api/v1/missions/types', headers={'Authorization': f'Bearer {mission_session_token}'})

    assert response.status_code == 200
    assert (await response.get_json())['mission_types'] == [
        {'name': 'Unsorted', 'tag': 3, 'category': 'unclassified', 'signoffs_required': 1},
        {'name': 'Night operation', 'tag': 42, 'category': 'tvt', 'signoffs_required': 2},
    ]


class TestMissionTestingApiEndpoints:
    @pytest.mark.asyncio
    async def test__test_iteration__creates_review_result(
        self, test_app, mission_session_token, db_mission_session, db_mission_test_group, db_iteration_1
    ):
        response = await test_app.post(
            f'/api/v1/missions/iteration/{db_iteration_1.uuid}/test',
            headers={'Authorization': f'Bearer {mission_session_token}'},
            json={'status': 'Passed', 'notes': {'briefing': 'looks good'}},
        )
        data = await response.get_json()

        assert response.status_code == 200
        assert 'result_uuid' in data

    @pytest.mark.asyncio
    async def test__cosign_review__creates_cosign(
        self, test_app, mission_session_token, db_mission_session, db_mission_test_group, db_test_result_1
    ):
        response = await test_app.post(
            f'/api/v1/missions/reviews/{db_test_result_1.uuid}/cosign',
            headers={'Authorization': f'Bearer {mission_session_token}'},
        )

        assert response.status_code == 201
