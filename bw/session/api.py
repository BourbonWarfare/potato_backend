import logging
from uuid import UUID

from bw.environment import ENVIRONMENT
from bw.missions.api import name_and_version_from_name, uuid_from_name_and_map
from bw.missions.missions import MissionHistoryStore, MissionStore
from bw.response import BadRequest, Created, JsonResponse, Ok
from bw.session.orbat import Orbat
from bw.session.session import SessionStore
from bw.state import State
from bw.web_event.session import MissionEndedEvent, SafeStartOffEvent, SessionStartedEvent
from bw.web_utils import define_api

logger = logging.getLogger('bw.session')


class SessionApi:
    @define_api
    async def register(self) -> JsonResponse:
        session = SessionStore().create_session(State.state)
        State.broker.publish(SessionStartedEvent(session=session.uuid))
        return JsonResponse({'id': session.uuid})

    @define_api
    async def finish(self, session_id: UUID) -> Ok:
        SessionStore().end_session(State.state, session_id)
        return Ok()

    @define_api
    async def get_latest_session(self) -> JsonResponse:
        session = SessionStore().get_latest_session(State.state)
        return JsonResponse({'id': session.uuid})

    @define_api
    async def finish_mission(
        self,
        session_id: UUID,
        mission_name_with_version: str,
        mission_map: str,
        starting_orbat: Orbat,
        final_orbat: Orbat,
    ) -> Created | BadRequest:
        if starting_orbat.player_count() < ENVIRONMENT.session_playercount_cutoff():
            return BadRequest()

        mission_name, _ = name_and_version_from_name(mission_name_with_version)
        mission_id = uuid_from_name_and_map(mission_name, mission_map)
        session = SessionStore().session_with_uuid(State.state, session_id)
        try:
            mission = MissionStore().mission_with_uuid(State.state, mission_id)
            iteration = MissionStore().iteration_with_mission_and_name(
                State.state, mission, f'{mission_name_with_version}.{mission_map}'
            )

            MissionHistoryStore().add_played_mission(State.state, mission, iteration, session, starting_orbat, final_orbat)

            State.broker.publish(
                MissionEndedEvent(
                    session=session.uuid,
                    mission=mission_id,
                    mission_name_with_version=mission_name_with_version,
                    iteration=iteration.uuid,
                    starting_orbat=starting_orbat,
                    final_orbat=final_orbat,
                )
            )
        except Exception as err:
            logger.warning(f'Failed to fetch mission information for {mission_id}: {err}')
            State.broker.publish(
                MissionEndedEvent(
                    session=session.uuid,
                    mission=mission_id,
                    mission_name_with_version=mission_name_with_version,
                    iteration=UUID(int=0),
                    starting_orbat=starting_orbat,
                    final_orbat=final_orbat,
                )
            )
            raise
        return Created()

    @define_api
    async def safe_start_ended(
        self,
        session_id: UUID,
        mission_name_with_version: str,
        mission_map: str,
        orbat: Orbat,
    ) -> Created | BadRequest:
        if orbat.player_count() < ENVIRONMENT.session_playercount_cutoff():
            return BadRequest()

        mission_name, _ = name_and_version_from_name(mission_name_with_version)
        mission_id = uuid_from_name_and_map(mission_name, mission_map)
        session = SessionStore().session_with_uuid(State.state, session_id)
        try:
            mission = MissionStore().mission_with_uuid(State.state, mission_id)
            iteration = MissionStore().iteration_with_mission_and_name(
                State.state, mission, f'{mission_name_with_version}.{mission_map}'
            )

            State.broker.publish(
                SafeStartOffEvent(
                    session=session.uuid,
                    mission=mission_id,
                    iteration=iteration.uuid,
                    orbat=orbat,
                )
            )
        except Exception as err:
            logger.warning(f'Failed to fetch mission information for {mission_id}: {err}')
            State.broker.publish(
                SafeStartOffEvent(
                    session=session.uuid,
                    mission=mission_id,
                    iteration=UUID(int=0),
                    orbat=orbat,
                )
            )
            raise
        return Created()
