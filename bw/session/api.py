import logging
from uuid import UUID

from bw.environment import ENVIRONMENT
from bw.error import BwServerError, ConflictError, IterationDoesNotExist
from bw.missions.api import name_and_version_from_name, uuid_from_name_and_map
from bw.missions.missions import MissionHistoryStore, MissionStore
from bw.response import BadRequest, Created, JsonResponse, Ok
from bw.session.orbat import Orbat
from bw.session.session import SessionStore
from bw.state import State
from bw.web_event.session import MissionEndedEvent, SafeStartOffEvent, SessionStartedEvent
from bw.web_utils import define_api

logger = logging.getLogger('bw.session')


def _mission_uuid_for_failed_report(server: str, uuid: UUID, error: Exception) -> UUID:
    # Keep the existing zero-iteration event, using the canonical UUID if only the iteration lookup failed.
    if isinstance(error, (IterationDoesNotExist, ConflictError)):
        try:
            return MissionStore().mission_with_uuid_in_server(State.state, uuid, server).uuid
        except BwServerError:
            pass
    return uuid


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
        server = ENVIRONMENT.session_default_server()
        try:
            canonical_uuid, iteration_uuid = MissionHistoryStore().add_played_mission(
                State.state,
                server,
                mission_id,
                f'{mission_name_with_version}.{mission_map}',
                session,
                starting_orbat,
                final_orbat,
            )

            State.broker.publish(
                MissionEndedEvent(
                    session=session.uuid,
                    mission=canonical_uuid,
                    mission_name_with_version=mission_name_with_version,
                    iteration=iteration_uuid,
                    starting_orbat=starting_orbat,
                    final_orbat=final_orbat,
                )
            )
        except Exception as err:
            logger.warning(f'Failed to fetch mission information for {mission_id}: {err}')
            State.broker.publish(
                MissionEndedEvent(
                    session=session.uuid,
                    mission=_mission_uuid_for_failed_report(server, mission_id, err),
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
        server = ENVIRONMENT.session_default_server()
        try:
            canonical_uuid, iteration_uuid = MissionStore().mission_iteration_for_report(
                State.state, server, mission_id, f'{mission_name_with_version}.{mission_map}'
            )

            State.broker.publish(
                SafeStartOffEvent(
                    session=session.uuid,
                    mission=canonical_uuid,
                    iteration=iteration_uuid,
                    orbat=orbat,
                )
            )
        except Exception as err:
            logger.warning(f'Failed to fetch mission information for {mission_id}: {err}')
            State.broker.publish(
                SafeStartOffEvent(
                    session=session.uuid,
                    mission=_mission_uuid_for_failed_report(server, mission_id, err),
                    iteration=UUID(int=0),
                    orbat=orbat,
                )
            )
            raise
        return Created()
