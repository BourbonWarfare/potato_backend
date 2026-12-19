import aiohttp

from bw.environment import ENVIRONMENT
from crons.cron import Cron


class EndSession(Cron):
    @staticmethod
    def cron_str() -> str:
        """
        Returns a cron-encoded string defining when this job will be run next
        """
        return '0 23 * * 0,3'

    async def request(self, session: aiohttp.ClientSession) -> None:
        print('Ending session!')
        base_url = f'{ENVIRONMENT.server_url()}/api/v1/session'
        async with session.get(f'{base_url}/current') as response:
            response.raise_for_status()
            session_id = (await response.json())['id']

        async with session.post(f'{base_url}/finish', json={'session_id': session_id}) as response:
            response.raise_for_status()
            print('finished session')
