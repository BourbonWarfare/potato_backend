from typing import Any

import aiohttp

from bw.environment import ENVIRONMENT
from bw.server_ops.arma.types import AutoUpdateOutcome
from bw.web_event.arma_ops import FoundOutOfDateMods
from crons.cron import Cron


class FindOutOfDateMods(Cron):
    @staticmethod
    def cron_str() -> str:
        """
        Returns a cron-encoded string defining when this job will be run next
        """
        return '*/20 6-22 * * *'

    async def request(self, session: aiohttp.ClientSession) -> None:
        print('Looking for out-of-date workshop mods')
        base_url = f'{ENVIRONMENT.server_url()}/api/v1/server_ops/arma'
        async with session.get(f'{base_url}/mods') as request:
            request.raise_for_status()
            mods_to_check = [mod['config_name'] for mod in (await request.json())['mods']]

        print(f'Found {len(mods_to_check)} mods to check')
        async with session.get(f'{base_url}/mods/out_of_date', json={'mods': mods_to_check}) as request:
            request.raise_for_status()
            out_of_date_mods: list[dict[str, Any]] = (await request.json())['mods_to_update']

        print(f'Found {len(out_of_date_mods)} out-of-date mods')
        if not out_of_date_mods:
            return

        for mod in out_of_date_mods:
            await self._try_update(session, base_url, mod)

        event = FoundOutOfDateMods(mods=out_of_date_mods)
        await self.push_event(event.encoded_string(), event.data())

    @staticmethod
    async def _try_update(session: aiohttp.ClientSession, base_url: str, mod: dict[str, Any]) -> None:
        mod.setdefault('affected_servers', None)
        mod['auto_update'] = AutoUpdateOutcome.DEFERRED
        if not mod['affected_servers']:
            return

        try:
            workshop_id = int(mod['workshop_id'])
            async with session.post(f'{base_url}/mod/{workshop_id}/update_if_safe') as request:
                request.raise_for_status()
                result = await request.json()
                mod['auto_update'] = AutoUpdateOutcome(result['auto_update'])
                if result.get('affected_servers') is not None:
                    mod['affected_servers'] = result['affected_servers']
        except (aiohttp.ClientError, TimeoutError, KeyError, ValueError, TypeError) as e:
            # Still notify about the mod, even if the update outcome could not be confirmed.
            mod['auto_update'] = AutoUpdateOutcome.FAILED
            print(f'Could not confirm automatic update for {mod.get("workshop_id")}: {e}')
