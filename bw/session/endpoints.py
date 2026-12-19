import logging
from uuid import UUID

from dacite import from_dict
from quart import Blueprint, render_template_string, request

from bw.auth.decorators import require_session, require_user_role
from bw.auth.roles import Roles
from bw.models.auth import User
from bw.response import JsonResponse, Ok
from bw.session.api import SessionApi
from bw.session.history import SessionHistoryStore, orbat_by_side
from bw.session.orbat import Orbat
from bw.state import State
from bw.web_utils import html_endpoint, json_endpoint, url_endpoint

logger = logging.getLogger('bw.session')


def _history_page() -> int:
    return max(1, request.args.get('page', default=1, type=int))


def define(api: Blueprint):
    @api.get('/history')
    @url_endpoint
    @require_session
    async def history(session_user: User) -> JsonResponse:
        return JsonResponse(SessionHistoryStore().page(State.state, _history_page()))

    @api.get('/history/<uuid:session_id>')
    @url_endpoint
    @require_session
    async def history_detail(session_user: User, session_id: UUID) -> JsonResponse:
        return JsonResponse(SessionHistoryStore().detail(State.state, session_id))

    @api.get('/history/<uuid:session_id>/attendance')
    @url_endpoint
    @require_session
    async def attendance(session_user: User, session_id: UUID) -> JsonResponse:
        return JsonResponse(SessionHistoryStore().attendance(State.state, session_id))

    @api.post('/register')
    @url_endpoint
    @require_session
    @require_user_role(Roles.can_manage_session)
    async def register(session_user: User) -> JsonResponse:
        logger.info('New session registered')
        return await SessionApi().register()

    @api.post('/finish')
    @json_endpoint
    @require_session
    @require_user_role(Roles.can_manage_session)
    async def finish(session_user: User, session_id: UUID) -> JsonResponse:
        logger.info('Finishing session')
        return await SessionApi().finish(session_id)

    @api.get('/current')
    @url_endpoint
    @require_session
    @require_user_role(Roles.can_manage_session)
    async def current_session(session_user: User) -> JsonResponse:
        logger.info('Getting latest session')
        return await SessionApi().get_latest_session()

    @api.post('/mission/finish')
    @json_endpoint
    @require_session
    @require_user_role(Roles.can_manage_session)
    async def finish_mission(
        session_user: User,
        session_id: UUID,
        mission_name_with_version: str,
        mission_map: str,
        starting_orbat: dict,
        final_orbat: dict,
    ) -> Ok:
        logger.info(f'Mission finished for session {session_id}')
        starting_orbat_casted = from_dict(data_class=Orbat, data=starting_orbat)
        final_orbat_casted = from_dict(data_class=Orbat, data=final_orbat)
        return await SessionApi().finish_mission(
            session_id, mission_name_with_version, mission_map, starting_orbat_casted, final_orbat_casted
        )

    @api.post('/mission/safeStart/disabled')
    @json_endpoint
    @require_session
    @require_user_role(Roles.can_manage_session)
    async def safe_start_disabled(
        session_user: User,
        session_id: UUID,
        mission_name_with_version: str,
        mission_map: str,
        orbat: dict,
    ) -> Ok:
        logger.info(f'Safe start ended for session {session_id}')
        orbat_casted = from_dict(data_class=Orbat, data=orbat)
        return await SessionApi().safe_start_ended(session_id, mission_name_with_version, mission_map, orbat_casted)


def define_html(frontend: Blueprint):
    @frontend.get('/')
    @html_endpoint(template_path='sessions/index.html', title='Sessions')
    async def history_page(html: str, logged_in: bool) -> str:
        history = SessionHistoryStore().page(State.state, _history_page())
        return await render_template_string(html, logged_in=logged_in, **history)

    @frontend.get('/<uuid:session_id>')
    @html_endpoint(template_path='sessions/detail.html', title='Session history')
    @require_session
    async def history_detail_page(html: str, session_user: User, session_id: UUID) -> str:
        detail = SessionHistoryStore().detail(State.state, session_id)
        return await render_template_string(html, session=detail, orbat_by_side=orbat_by_side)
