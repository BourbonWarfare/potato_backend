from datetime import UTC, datetime
from hashlib import sha256
from unittest.mock import AsyncMock, Mock, call

import pytest

from bw.error import BwServerError, ModHasDll, NoProcessWithNameAndNamespace
from bw.response import JsonResponse, Ok
from bw.server_ops.arma.api import ArmaApi
from bw.server_ops.arma.mod import Mod, Modlist, SteamWorkshopDetails, WorkshopId
from bw.server_ops.arma.server import Server
from bw.server_ops.process.status import Arma3ServerStatus
from bw.state import State
from bw.web_event.arma_ops import ServerModUpdateEvent


@pytest.fixture
def mod(tmp_path):
    return Mod(name='ACE', config_name='ace', directory=tmp_path / 'downloads', workshop_id=WorkshopId(123))


@pytest.fixture
def workshop_details(mod):
    return SteamWorkshopDetails(mod.workshop_id, 'ACE', 2048, datetime(2026, 12, 19, tzinfo=UTC), '')


@pytest.fixture
def servers(tmp_path, monkeypatch, mod):
    modlists = {}
    monkeypatch.setattr('bw.server_ops.arma.mod.MODLISTS', modlists)
    monkeypatch.setattr('bw.server_ops.arma.server.MODLISTS', modlists)
    Modlist('uses_ace', mods=[mod])
    Modlist('other')
    servers = {}
    for name, modlist, tags, port in [
        ('offline', 'uses_ace', '[]', 2302),
        ('training', 'uses_ace', '["safe"]', 2402),
        ('unrelated', 'other', '[]', 2502),
    ]:
        (tmp_path / f'{name}.toml').write_text(
            f'[server]\nmodlist = "{modlist}"\ntags = {tags}\nport = {port}\nhc_count = 0\n', encoding='utf-8'
        )
        servers[name] = Server(tmp_path, name)
    monkeypatch.setattr('bw.server_ops.arma.api.SERVER_MAP', servers)
    return servers


@pytest.fixture
def update(mocker, mod, workshop_details, servers):
    mocker.patch('bw.server_ops.arma.api.fetch_mod_details_from_workshop', return_value={mod.workshop_id: workshop_details})
    mocker.patch('bw.server_ops.arma.api.ModStore.get_out_of_date_mods', return_value=[mod])
    record = mocker.patch('bw.server_ops.arma.api.ModStore.bulk_update_mods')
    download = mocker.patch.object(ArmaApi, '_download_workshop_mods')
    deploy = mocker.patch.object(ArmaApi, 'deploy_mods', return_value=Ok())
    mocker.patch.object(ArmaApi, 'deploy_keys', return_value=Ok())
    query = mocker.patch.object(
        ArmaApi, 'server_steam_status', new_callable=AsyncMock, return_value=JsonResponse({'result': 'success', 'players': 0})
    )
    process = mocker.patch('bw.server_ops.arma.api.Arma3Api').return_value
    process.server_status.side_effect = lambda state, server: Arma3ServerStatus(server is not servers['offline'], [])
    process.stop_server.return_value = Arma3ServerStatus(False, [])
    broker = mocker.patch.object(State, 'broker', create=True)
    return Mock(process=process, download=download, deploy=deploy, query=query, record=record, broker=broker, state=Mock())


@pytest.mark.asyncio
async def test__get_out_of_date_workshop_mods__lists_all_and_only_affected_servers(update, mod, workshop_details):
    response = await ArmaApi().get_out_of_date_workshop_mods(update.state, [mod])

    assert response['mods_to_update'] == [workshop_details.to_json() | {'affected_servers': ['offline', 'training']}]


@pytest.mark.asyncio
async def test__update_mods__updates_shared_mod_for_offline_and_safe_empty_servers(update, mod, servers):
    response = await ArmaApi().update_mods(update.state, [mod], only_if_safe=True)

    assert await response.get_json() == {'auto_update': 'updated', 'affected_servers': ['offline', 'training']}
    update.query.assert_awaited_once_with('localhost', 2403)
    update.process.stop_server.assert_called_once_with(update.state, servers['training'])
    update.process.start_server.assert_called_once_with(update.state, servers['training'])
    update.download.assert_awaited_once_with([mod])
    update.record.assert_called_once()
    assert isinstance(update.broker.publish.call_args.args[0], ServerModUpdateEvent)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    'status',
    [
        {'result': 'success', 'players': 1},
        {'result': 'success'},
        {'result': 'success', 'players': False},
        {'result': 'unresponsive'},
    ],
)
async def test__update_mods__defers_every_server_if_player_count_is_nonzero_or_unknown(update, mod, status):
    update.query.return_value = JsonResponse(status.copy())

    response = await ArmaApi().update_mods(update.state, [mod], only_if_safe=True)

    assert await response.get_json() == {'auto_update': 'deferred', 'affected_servers': ['offline', 'training']}
    update.process.stop_server.assert_not_called()
    update.download.assert_not_awaited()
    update.deploy.assert_not_called()
    update.record.assert_not_called()


@pytest.mark.asyncio
async def test__update_mods__untagged_server_that_comes_online_blocks_the_whole_update(update, mod):
    offline = Arma3ServerStatus(False, [])
    online = Arma3ServerStatus(True, [])
    update.process.server_status.side_effect = [offline, online, online, online]

    response = await ArmaApi().update_mods(update.state, [mod], only_if_safe=True)

    assert response['auto_update'] == 'deferred'
    update.process.stop_server.assert_not_called()
    update.download.assert_not_awaited()


@pytest.mark.asyncio
async def test__update_mods__defers_running_untagged_server_even_if_query_would_say_empty(update, mod):
    update.process.server_status.side_effect = None
    update.process.server_status.return_value = Arma3ServerStatus(True, [])

    response = await ArmaApi().update_mods(update.state, [mod], only_if_safe=True)

    assert response['auto_update'] == 'deferred'
    update.query.assert_not_awaited()
    update.process.stop_server.assert_not_called()
    update.download.assert_not_awaited()


@pytest.mark.asyncio
async def test__update_mods__can_update_an_offline_server_without_a_process_record(update, mod):
    update.process.server_status.side_effect = NoProcessWithNameAndNamespace('arma', 'offline')

    response = await ArmaApi().update_mods(update.state, [mod], only_if_safe=True)

    assert response['auto_update'] == 'updated'
    update.query.assert_not_awaited()
    update.process.stop_server.assert_not_called()
    update.process.start_server.assert_not_called()
    update.download.assert_awaited_once()


@pytest.mark.asyncio
async def test__update_mods__does_not_touch_servers_if_mod_is_no_longer_reported_outdated(mocker, update, mod):
    mocker.patch('bw.server_ops.arma.api.ModStore.get_out_of_date_mods', return_value=[])

    response = await ArmaApi().update_mods(update.state, [mod], only_if_safe=True)

    assert await response.get_json() == {'auto_update': 'not_updated', 'affected_servers': None}
    update.process.server_status.assert_not_called()
    update.download.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize('only_if_safe', [False, True], ids=['manual', 'automatic'])
async def test__update_mods__checks_requested_mod_even_when_up_to_date(mocker, update, mod, only_if_safe):
    mocker.patch('bw.server_ops.arma.api.ModStore.get_out_of_date_mods', return_value=[])
    mod.download_path().mkdir(parents=True)
    (mod.download_path() / 'unexpected.DLL').touch()

    response = await ArmaApi().update_mods(update.state, [mod], only_if_safe=only_if_safe)

    assert response.status_code == 409
    assert 'unexpected.DLL' in await response.get_data(as_text=True)
    update.download.assert_not_awaited()
    update.record.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize('allow_dll', [False, True], ids=['blocked', 'allowlisted'])
async def test__update_mods__checks_downloaded_mod_without_an_affected_server(mocker, update, mod, allow_dll):
    mocker.patch('bw.server_ops.arma.api.SERVER_MAP', {})
    mod.allow_dll = allow_dll

    async def download(_mods):
        mod.download_path().mkdir(parents=True)
        (mod.download_path() / 'new.dll').touch()

    update.download.side_effect = download

    response = await ArmaApi().update_mods(update.state, [mod])

    update.download.assert_awaited_once_with([mod])
    update.deploy.assert_not_called()
    if allow_dll:
        assert response.status_code == 200
        update.record.assert_called_once()
    else:
        assert response.status_code == 409
        assert 'new.dll' in await response.get_data(as_text=True)
        update.record.assert_not_called()
        update.broker.publish.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize('approved', [True, False], ids=['matches-new-pin', 'mismatches-new-pin'])
async def test__update_mods__checks_new_pbo_pin_against_replacement_files(mocker, update, mod, approved):
    mocker.patch('bw.server_ops.arma.api.SERVER_MAP', {})
    mod.file_hashes = {'addons/example.pbo': sha256(b'approved update').hexdigest()}
    pbo = mod.download_path() / 'addons' / 'example.pbo'
    pbo.parent.mkdir(parents=True)
    pbo.write_bytes(b'old version')

    async def download(_mods):
        pbo.write_bytes(b'approved update' if approved else b'unexpected update')

    update.download.side_effect = download

    response = await ArmaApi().update_mods(update.state, [mod])

    update.download.assert_awaited_once_with([mod])
    if approved:
        assert response.status_code == 200
        update.record.assert_called_once()
    else:
        assert response.status_code == 409
        assert 'addons/example.pbo (SHA-256 mismatch)' in await response.get_data(as_text=True)
        update.record.assert_not_called()


@pytest.mark.asyncio
async def test__update_mods__relinks_all_affected_servers_when_one_deploy_reports_a_dll(update, mod, servers):
    update.deploy.return_value = ModHasDll(mod.name, iter(['unexpected.dll'])).as_response_code()
    update.process.start_server.side_effect = lambda *_args: update.deploy.assert_has_calls(
        [call('offline'), call('training')], any_order=True
    )

    response = await ArmaApi().update_mods(update.state, [mod], only_if_safe=True)

    assert response.status_code == 409
    update.process.start_server.assert_called_once_with(update.state, servers['training'])
    update.record.assert_not_called()


@pytest.mark.asyncio
async def test__update_mods__restores_stopped_server_when_download_fails(update, mod, servers):
    update.download.side_effect = BwServerError('SteamCMD failed')

    response = await ArmaApi().update_mods(update.state, [mod], only_if_safe=True)

    assert response.status_code == 500
    update.process.start_server.assert_called_once_with(update.state, servers['training'])
    update.deploy.assert_not_called()
    update.record.assert_not_called()
