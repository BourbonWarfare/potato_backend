from unittest.mock import AsyncMock, MagicMock

import aiohttp
import pytest

from crons.cron_end_session import EndSession


@pytest.fixture
def session(mocker):
    mocker.patch('crons.cron_end_session.ENVIRONMENT.server_url', return_value='https://hub.example')
    client = MagicMock(spec=aiohttp.ClientSession)
    client.get.return_value.__aenter__.return_value = MagicMock(spec=aiohttp.ClientResponse)
    client.post.return_value.__aenter__.return_value = MagicMock(spec=aiohttp.ClientResponse)
    return client


@pytest.mark.asyncio
async def test__end_session__posts_current_id_as_json(session):
    session_id = '10000000-0000-0000-0000-000000000001'
    current = session.get.return_value.__aenter__.return_value
    current.json.return_value = {'id': session_id}
    finish = session.post.return_value.__aenter__.return_value

    await EndSession(AsyncMock()).request(session)

    session.get.assert_called_once_with('https://hub.example/api/v1/session/current')
    current.raise_for_status.assert_called_once_with()
    session.post.assert_called_once_with('https://hub.example/api/v1/session/finish', json={'session_id': session_id})
    finish.raise_for_status.assert_called_once_with()


@pytest.mark.asyncio
async def test__end_session__does_not_post_when_lookup_fails(session):
    current = session.get.return_value.__aenter__.return_value
    current.raise_for_status.side_effect = aiohttp.ClientResponseError(None, (), status=403)

    with pytest.raises(aiohttp.ClientResponseError) as exc_info:
        await EndSession(AsyncMock()).request(session)

    assert exc_info.value.status == 403
    session.post.assert_not_called()
