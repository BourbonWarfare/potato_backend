from unittest.mock import AsyncMock, MagicMock, call

import aiohttp
import pytest

from bw.web_event.arma_ops import FoundOutOfDateMods
from crons.cron_find_out_of_date_mods import FindOutOfDateMods

BASE_URL = 'https://hub.example/api/v1/server_ops/arma'


def http_response(payload=None, error=None):
    response = MagicMock(spec=aiohttp.ClientResponse)
    response.json.return_value = payload
    response.raise_for_status.side_effect = error
    context = MagicMock()
    context.__aenter__.return_value = response
    return context


@pytest.fixture
def session(mocker):
    mocker.patch('crons.cron_find_out_of_date_mods.ENVIRONMENT.server_url', return_value='https://hub.example')
    return MagicMock(spec=aiohttp.ClientSession)


@pytest.mark.asyncio
async def test__find_out_of_date_mods__notifies_for_updated_deferred_and_failed_mods(session):
    mods = [
        {'workshop_id': '1', 'title': 'Updated', 'affected_servers': ['training']},
        {'workshop_id': '2', 'title': 'Deferred', 'affected_servers': ['live', 'training']},
        {'workshop_id': '3', 'title': 'Failed', 'affected_servers': ['offline']},
        {'workshop_id': '4', 'title': 'Unused', 'affected_servers': []},
        {'workshop_id': '5', 'title': 'Unknown impact', 'affected_servers': None},
    ]
    session.get.side_effect = [
        http_response({'mods': [{'config_name': f'mod_{mod["workshop_id"]}'} for mod in mods]}),
        http_response({'mods_to_update': [mod.copy() for mod in mods]}),
    ]
    session.post.side_effect = [
        http_response({'auto_update': 'updated', 'affected_servers': ['training']}),
        http_response({'auto_update': 'deferred', 'affected_servers': ['live', 'training']}),
        http_response(error=TimeoutError('update timed out')),
    ]
    publish = AsyncMock()

    await FindOutOfDateMods(publish).request(session)

    assert session.get.call_args_list == [
        call(f'{BASE_URL}/mods'),
        call(f'{BASE_URL}/mods/out_of_date', json={'mods': ['mod_1', 'mod_2', 'mod_3', 'mod_4', 'mod_5']}),
    ]
    assert session.post.call_args_list == [call(f'{BASE_URL}/mod/{mod_id}/update_if_safe') for mod_id in (1, 2, 3)]
    event = FoundOutOfDateMods(
        mods=[
            mod | {'auto_update': outcome}
            for mod, outcome in zip(mods, ['updated', 'deferred', 'failed', 'deferred', 'deferred'], strict=True)
        ]
    )
    publish.assert_awaited_once_with(event.encoded_string(), event.data())


@pytest.mark.asyncio
@pytest.mark.parametrize(('outcome', 'expected'), [('not_updated', 'not_updated'), ('unrecognized', 'failed')])
async def test__try_update__keeps_detected_servers_if_update_does_not_return_them(session, outcome, expected):
    mod = {'workshop_id': '1', 'affected_servers': ['training']}
    session.post.return_value = http_response({'auto_update': outcome, 'affected_servers': None})

    await FindOutOfDateMods._try_update(session, BASE_URL, mod)

    assert mod == {'workshop_id': '1', 'affected_servers': ['training'], 'auto_update': expected}


@pytest.mark.asyncio
async def test__find_out_of_date_mods__does_not_notify_or_update_when_up_to_date(session):
    session.get.side_effect = [
        http_response({'mods': [{'config_name': 'mod_a'}]}),
        http_response({'mods_to_update': []}),
    ]
    publish = AsyncMock()

    await FindOutOfDateMods(publish).request(session)

    session.post.assert_not_called()
    publish.assert_not_awaited()
