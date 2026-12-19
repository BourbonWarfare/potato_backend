import aiofiles
from quart import Blueprint, Quart, render_template_string

from bw.auth.endpoints import define_auth, define_group, define_profile_html, define_user
from bw.auth.endpoints import define_html as define_auth_html
from bw.environment import ENVIRONMENT
from bw.missions.endpoints import define as missions_define
from bw.missions.endpoints import define_html as missions_define_html
from bw.realtime.endpoints import define as realtime_define
from bw.response import Found, Ok, WebResponse
from bw.server_ops.endpoints import define as server_ops_define
from bw.server_ops.endpoints import define_html as server_ops_define_html
from bw.session.endpoints import define as sessions_define
from bw.session.endpoints import define_html as session_define_html
from bw.web_utils import chunk_file_response, html_endpoint, url_endpoint


def define(app: Quart):
    @app.get('/healthcheck')
    async def healthcheck() -> Ok:
        return Ok()

    @app.get('/.well-known/change-password')
    async def well_known_change_password() -> Found:
        return Found('/user/profile#profile-password')

    if not ENVIRONMENT.has_nginx():

        @app.get('/static/css/<string:path>')
        @url_endpoint
        async def static_css(path: str) -> WebResponse:
            file = await aiofiles.open(f'static/css/{path}')
            return chunk_file_response(file, mimetype='text/css')

        @app.get('/static/svg/<string:path>')
        @url_endpoint
        async def static_svg(path: str) -> WebResponse:
            file = await aiofiles.open(f'static/svg/{path}', mode='rb')
            return chunk_file_response(file, mimetype='image/svg+xml')

        @app.get('/static/xml/<string:path>')
        @url_endpoint
        async def static_xml(path: str) -> WebResponse:
            file = await aiofiles.open(f'static/xml/{path}', mode='rb')
            return chunk_file_response(file, mimetype='text/xml')

        @app.get('/static/img/<string:path>')
        @url_endpoint
        async def static_image(path: str) -> WebResponse:
            filetype, _, _ = (s.lower() for s in path.rpartition('.'))
            if filetype == 'jpg' or filetype == 'jpeg':
                mimetype = 'image/jpeg'
            else:
                mimetype = 'image/png'
            file = await aiofiles.open(f'static/img/{path}', mode='rb')
            return chunk_file_response(file, mimetype=mimetype)

    api_blueprint = Blueprint('bw_api', __name__, url_prefix='/api/v1')
    local_blueprint = Blueprint('bw_api_local', __name__, url_prefix='/api/local')
    html_blueprint = Blueprint('bw_frontend', __name__, url_prefix='/')

    @html_blueprint.get('/')
    @html_endpoint(template_path='home.html', title='Bourbon Warfare Hub')
    async def homepage(html: str, logged_in: bool) -> str:
        return await render_template_string(html, logged_in=logged_in)

    html_parts_blueprint = Blueprint('bw_frontend_parts', __name__, url_prefix='/html')

    auth_parts_blueprint = Blueprint('auth_frontend_parts', __name__, url_prefix='/auth')
    auth_html_blueprint = Blueprint('auth_frontend', __name__, url_prefix='/auth')

    missions_parts_blueprint = Blueprint('missions_frontend_parts', __name__, url_prefix='/missions')
    missions_html_blueprint = Blueprint('missions_frontend', __name__, url_prefix='/missions')

    session_parts_blueprint = Blueprint('session_frontend_parts', __name__, url_prefix='/session')
    session_html_blueprint = Blueprint('session_frontend', __name__, url_prefix='/session')
    user_html_blueprint = Blueprint('user_frontend', __name__, url_prefix='/user')
    server_ops_parts_blueprint = Blueprint('server_ops_frontend_parts', __name__, url_prefix='/server_ops')
    server_ops_html_blueprint = Blueprint('server_ops_frontend', __name__, url_prefix='/server_ops')

    define_auth_html(auth_html_blueprint, auth_parts_blueprint)
    define_profile_html(user_html_blueprint)
    missions_define_html(missions_html_blueprint, missions_parts_blueprint)
    session_define_html(session_html_blueprint, session_parts_blueprint)
    server_ops_define_html(server_ops_html_blueprint, server_ops_parts_blueprint)

    html_blueprint.register_blueprint(auth_html_blueprint)
    html_blueprint.register_blueprint(missions_html_blueprint)
    html_blueprint.register_blueprint(user_html_blueprint)
    html_blueprint.register_blueprint(server_ops_html_blueprint)

    html_parts_blueprint.register_blueprint(auth_parts_blueprint)
    html_parts_blueprint.register_blueprint(missions_parts_blueprint)
    html_parts_blueprint.register_blueprint(server_ops_parts_blueprint)

    auth_blueprint = Blueprint('auth', __name__, url_prefix='/auth')
    user_blueprint = Blueprint('user', __name__, url_prefix='/user')
    local_user_blueprint = Blueprint('user_local', __name__, url_prefix='/user')
    group_blueprint = Blueprint('group', __name__, url_prefix='/group')
    mission_blueprint = Blueprint('missions', __name__, url_prefix='/missions')
    server_ops_blueprint = Blueprint('server_ops', __name__, url_prefix='/server_ops')
    realtime_blueprint = Blueprint('realtime', __name__, url_prefix='/realtime')
    sessions_blueprint = Blueprint('sessions', __name__, url_prefix='/session')

    define_auth(auth_blueprint)
    define_user(user_blueprint, local_user_blueprint)
    define_group(group_blueprint)
    missions_define(mission_blueprint)
    server_ops_define(server_ops_blueprint)
    realtime_define(realtime_blueprint)
    sessions_define(sessions_blueprint)

    api_blueprint.register_blueprint(html_parts_blueprint)
    api_blueprint.register_blueprint(mission_blueprint)
    api_blueprint.register_blueprint(auth_blueprint)
    api_blueprint.register_blueprint(user_blueprint)
    api_blueprint.register_blueprint(group_blueprint)
    api_blueprint.register_blueprint(server_ops_blueprint)
    api_blueprint.register_blueprint(realtime_blueprint)
    api_blueprint.register_blueprint(sessions_blueprint)

    local_blueprint.register_blueprint(local_user_blueprint)

    app.register_blueprint(api_blueprint)
    app.register_blueprint(local_blueprint)
    app.register_blueprint(html_blueprint)
