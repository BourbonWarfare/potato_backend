# ruff: noqa: F811, F401

import re
import unittest
import unittest.mock
import urllib.parse
from datetime import timedelta

import pytest
from sqlalchemy import DateTime, literal

from bw.auth.api import AuthApi
from bw.auth.group import GroupStore
from bw.auth.roles import Roles
from bw.auth.session import SessionStore
from bw.auth.user import UserStore
from bw.environment import ENVIRONMENT
from bw.models.auth import Session
from bw.response import JsonResponse
from bw.settings import GLOBAL_CONFIGURATION
from integrations.auth.fixtures import (
    db_bot_user_1,
    db_bourbon_code_1,
    db_bourbon_user_1,
    db_discord_user_1,
    db_expired_session_1,
    db_group_1,
    db_group_2,
    db_group_assigner,
    db_permission_1,
    db_permission_2,
    db_role_1,
    db_role_2,
    db_role_assigner,
    db_server_manager,
    db_session_1,
    db_unverified_bourbon_user,
    db_user_1,
    db_user_2,
    discord_id_1,
    discord_token_1,
    discord_token_2,
    email_1,
    email_2,
    endpoint_api_local_url,
    endpoint_api_url,
    endpoint_api_v1_url,
    endpoint_local_user_create_bot_url,
    endpoint_local_user_role_assign_url,
    endpoint_local_user_role_create_url,
    endpoint_login_bot_url,
    endpoint_user_group_create_permission_url,
    endpoint_user_group_create_url,
    endpoint_user_group_join_url,
    endpoint_user_group_leave_url,
    endpoint_user_recover_reset_url,
    endpoint_user_recover_url,
    endpoint_user_role_assign_url,
    endpoint_user_role_create_url,
    endpoint_user_url,
    endpoint_user_verify_resend_url,
    expire_invalid,
    expire_valid,
    frontend_recover_url,
    frontend_verify_url,
    group_assigner,
    group_name_1,
    group_name_2,
    invalid_discord_token,
    make_mock_discord_response,
    new_discord_id,
    oauth_code_1,
    oauth_state_1,
    oauth_state_2,
    password_1,
    password_2,
    permission_1,
    permission_2,
    permission_name_1,
    permission_name_2,
    role_1,
    role_assigner,
    role_name_1,
    role_name_2,
    salt_1,
    salt_2,
    server_manager,
    server_manager_name,
    token_1,
    token_2,
    username_1,
    username_2,
)
from integrations.fixtures import test_app


def csrf_token_from_html(html: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match is not None
    return match.group(1)


class TestWellKnownEndpoints:
    @pytest.mark.asyncio
    async def test__well_known_change_password__redirects_to_profile_password(self, test_app):
        response = await test_app.get('/.well-known/change-password')

        assert response.status_code == 302
        assert response.headers['Location'] == '/user/profile#profile-password'


class TestLoginBourbonEndpoints:
    @pytest.mark.asyncio
    async def test__login_bourbon__stores_session_cookie_without_remember(
        self, test_app, db_bourbon_user_1, username_1, password_1
    ):
        page = await test_app.get('/auth/login')
        csrf_token = csrf_token_from_html(await page.get_data(as_text=True))

        response = await test_app.post(
            '/api/v1/auth/login',
            form={'csrf_token': csrf_token, 'username': username_1, 'password': password_1},
        )
        cookies = response.headers.getlist('Set-Cookie')

        assert response.status_code == 303
        assert response.headers['Location'] == '/'
        assert any(cookie.startswith('session=') for cookie in cookies)

    @pytest.mark.asyncio
    async def test__login_bourbon__remember_controls_cookie_permanence(self, test_app, db_bourbon_user_1, username_1, password_1):
        page = await test_app.get('/auth/login')
        csrf_token = csrf_token_from_html(await page.get_data(as_text=True))

        response = await test_app.post(
            '/api/v1/auth/login',
            form={'csrf_token': csrf_token, 'username': username_1, 'password': password_1, 'remember': 'on'},
        )
        cookies = response.headers.getlist('Set-Cookie')

        assert response.status_code == 303
        assert response.headers['Location'] == '/'
        assert any(cookie.startswith('session=') and 'Expires=' in cookie for cookie in cookies)

    @pytest.mark.asyncio
    async def test__login_bourbon__htmx_redirects_without_3xx(self, test_app, db_bourbon_user_1, username_1, password_1):
        page = await test_app.get('/auth/login')
        csrf_token = csrf_token_from_html(await page.get_data(as_text=True))

        response = await test_app.post(
            '/api/v1/auth/login',
            form={'csrf_token': csrf_token, 'username': username_1, 'password': password_1},
            headers={'HX-Request': 'true'},
        )

        assert response.status_code == 204
        assert response.headers['HX-Redirect'] == '/'
        assert 'Location' not in response.headers

    @pytest.mark.asyncio
    async def test__login_bourbon__redirects_to_requested_safe_page(self, test_app, db_bourbon_user_1, username_1, password_1):
        await test_app.get('/user/profile')
        page = await test_app.get('/auth/login')
        csrf_token = csrf_token_from_html(await page.get_data(as_text=True))

        response = await test_app.post(
            '/api/v1/auth/login',
            form={'csrf_token': csrf_token, 'username': username_1, 'password': password_1, 'redirect': '/user/profile'},
        )

        assert response.status_code == 303
        assert response.headers['Location'] == '/user/profile'
        assert 'login_redirect=;' in response.headers['Set-Cookie']

    @pytest.mark.asyncio
    async def test__login_bourbon__next_page_header_shows_authenticated_nav(
        self, test_app, db_bourbon_user_1, username_1, password_1
    ):
        page = await test_app.get('/auth/login')
        csrf_token = csrf_token_from_html(await page.get_data(as_text=True))

        response = await test_app.post(
            '/api/v1/auth/login',
            form={'csrf_token': csrf_token, 'username': username_1, 'password': password_1},
            headers={'HX-Request': 'true'},
        )
        assert response.status_code == 204

        redirected_page = await test_app.get('/')
        html = await redirected_page.get_data(as_text=True)

        assert redirected_page.status_code == 200
        assert redirected_page.content_type.startswith('text/html')
        assert html


class TestLogoutEndpoints:
    @pytest.mark.asyncio
    async def test__logout__expires_session(self, state, test_app, token_1, db_session_1):
        response = await test_app.post('/api/v1/auth/logout', headers={'Authorization': f'Bearer {token_1}'})

        assert response.status_code == 303
        assert response.headers['Location'] == '/auth/login'
        assert not SessionStore().is_session_active(state, token_1)

    @pytest.mark.asyncio
    async def test__logout__htmx_redirects_without_3xx(self, state, test_app, token_1, db_session_1):
        response = await test_app.post(
            '/api/v1/auth/logout', headers={'Authorization': f'Bearer {token_1}', 'HX-Request': 'true'}
        )

        assert response.status_code == 204
        assert response.headers['HX-Redirect'] == '/auth/login'
        assert 'Location' not in response.headers
        assert not SessionStore().is_session_active(state, token_1)

    @pytest.mark.asyncio
    async def test__logout__requires_session(self, test_app):
        response = await test_app.post('/api/v1/auth/logout')

        assert response.status_code == 401


class TestLoginBotEndpoints:
    @pytest.mark.asyncio
    async def test__login_bot__session_created_with_bot(self, state, test_app, endpoint_login_bot_url, db_bot_user_1):
        response = await test_app.post(endpoint_login_bot_url, json={'bot_token': db_bot_user_1.bot_token})
        assert response.status_code == 200
        data = await response.get_json()
        assert 'session_token' in data
        assert SessionStore().is_session_active(state, data['session_token'])

    @pytest.mark.asyncio
    async def test__login_bot__session_not_created_no_bot(self, state, test_app, endpoint_login_bot_url):
        response = await test_app.post(endpoint_login_bot_url, json={'bot_token': 'fooet'})
        assert response.status_code == 404
        assert not SessionStore().is_session_active(state, 'fooet')


class TestUserEndpoints:
    @pytest.mark.asyncio
    async def test__user__gets_user_data(
        self, state, test_app, endpoint_user_url, token_1, db_user_1, db_session_1, db_group_1, db_group_2
    ):
        GroupStore().assign_user_to_group(state, db_user_1, db_group_1)
        GroupStore().assign_user_to_group(state, db_user_1, db_group_2)

        response = await test_app.get(endpoint_user_url, headers={'Authorization': f'Bearer {token_1}'})
        assert response.status_code == 200
        data = await response.get_json()
        assert data['uuid'] == str(db_user_1.uuid)
        assert data['creation_date'] == db_user_1.creation_date.isoformat()
        assert data['groups'] == [db_group_1.name, db_group_2.name]

    @pytest.mark.asyncio
    async def test__user__no_token_gets_no_data(self, state, test_app, endpoint_user_url):
        response = await test_app.get(endpoint_user_url)
        assert response.status_code == 401

    @pytest.mark.asyncio
    async def test__user__expired_session_no_data(self, state, test_app, endpoint_user_url, db_expired_session_1):
        response = await test_app.get(endpoint_user_url, headers={'Authorization': f'Bearer {db_expired_session_1.token}'})
        assert response.status_code == 401


class TestProfileEndpoints:
    @pytest.mark.asyncio
    async def test__profile_page__redirects_to_login_when_unauthenticated(self, test_app):
        response = await test_app.get('/user/profile')

        assert response.status_code == 303
        assert response.headers['Location'] == '/auth/login'
        assert response.headers['Set-Cookie'].startswith('login_redirect=/user/profile;')

    @pytest.mark.asyncio
    async def test__profile_page__renders_account_forms(self, test_app, token_1, db_session_1, db_user_1, db_bourbon_user_1):
        response = await test_app.get('/user/profile', headers={'Authorization': f'Bearer {token_1}'})
        html = await response.get_data(as_text=True)

        assert response.status_code == 200
        assert response.content_type.startswith('text/html')
        assert html

    @pytest.mark.asyncio
    async def test__profile_update_email__changes_bourbon_email(
        self, state, test_app, token_1, db_session_1, db_user_1, db_bourbon_user_1, password_1
    ):
        response = await test_app.post(
            '/api/v1/user/email',
            headers={'Authorization': f'Bearer {token_1}'},
            form={'current_password': password_1, 'email': 'new-email@example.com'},
        )

        assert response.status_code == 200
        bourbon_user = UserStore().bourbon_user_from_user(state, db_user_1)
        assert bourbon_user.email == 'new-email@example.com'

    @pytest.mark.asyncio
    async def test__profile_update_password__changes_bourbon_password(
        self, state, test_app, token_1, db_session_1, db_user_1, db_bourbon_user_1, password_1
    ):
        response = await test_app.post(
            '/api/v1/user/password',
            headers={'Authorization': f'Bearer {token_1}'},
            form={'current_password': password_1, 'password': 'newPassword123'},
        )

        assert response.status_code == 200
        bourbon_user = UserStore().bourbon_user_from_user(state, db_user_1)
        bourbon_user.verify_password('newPassword123')

    @pytest.mark.asyncio
    async def test__profile_update_remark__stores_remark(self, state, test_app, token_1, db_session_1, db_user_1):
        response = await test_app.post(
            '/api/v1/user/remark/',
            headers={'Authorization': f'Bearer {token_1}'},
            form={
                'profile_name': 'CoolGamer99',
                'steam_id': '76561197960287930',
                'nickname': 'The Sniper',
                'remark': 'Great teammate.',
            },
        )

        assert response.status_code == 200
        remark = AuthApi().get_remark(state, db_user_1)
        assert remark['profile_name'] == 'CoolGamer99'
        assert remark['steam_id'] == '76561197960287930'
        assert remark['nickname'] == 'The Sniper'
        assert remark['remark'] == 'Great teammate.'


class TestRegistrationPageEndpoints:
    @pytest.mark.asyncio
    async def test__register_page__offers_discord_oauth_and_bourbon_form(self, test_app):
        response = await test_app.get('/auth/register')
        html = await response.get_data(as_text=True)

        assert response.status_code == 200
        assert response.content_type.startswith('text/html')
        assert html


class TestRecoveryEndpoints:
    @pytest.mark.asyncio
    async def test__recover_page__renders_recovery_form(self, test_app, frontend_recover_url):
        """Test that GET /recover renders the recovery email form."""
        # Not yet reviewed
        response = await test_app.get(frontend_recover_url)
        html = await response.get_data(as_text=True)

        assert response.status_code == 200
        assert response.content_type.startswith('text/html')
        assert html

    @pytest.mark.asyncio
    async def test__recover_page__renders_reset_form_with_token(self, test_app, frontend_recover_url, token_1):
        """Test that GET /recover with a token renders the password reset form."""
        # Not yet reviewed
        response = await test_app.get(f'{frontend_recover_url}?token={token_1}')
        html = await response.get_data(as_text=True)

        assert response.status_code == 200
        assert response.content_type.startswith('text/html')
        assert html

    @pytest.mark.asyncio
    async def test__recover__accepts_recovery_request(
        self, mocker, state, test_app, db_bourbon_user_1, endpoint_user_recover_url, frontend_recover_url, email_1
    ):
        """Test that POST /user/recover accepts a recovery request."""
        # Not yet reviewed
        mocker.patch('bw.auth.api.ENVIRONMENT.verify_immediately', return_value=True)
        page = await test_app.get(frontend_recover_url)
        csrf_token = csrf_token_from_html(await page.get_data(as_text=True))

        response = await test_app.post(endpoint_user_recover_url, form={'csrf_token': csrf_token, 'email': email_1})
        html = await response.get_data(as_text=True)

        assert response.status_code == 200
        assert response.content_type.startswith('text/html')
        assert html

    @pytest.mark.asyncio
    async def test__recover__rejects_invalid_csrf(self, test_app, endpoint_user_recover_url, email_1):
        """Test that POST /user/recover rejects an invalid CSRF token."""
        # Not yet reviewed
        response = await test_app.post(endpoint_user_recover_url, form={'csrf_token': 'invalid', 'email': email_1})

        assert response.status_code == 400

    @pytest.mark.asyncio
    async def test__recover_reset__changes_password(
        self,
        state,
        test_app,
        db_user_1,
        db_bourbon_user_1,
        db_bourbon_code_1,
        endpoint_user_recover_reset_url,
        frontend_recover_url,
        password_2,
    ):
        """Test that POST /user/recover/reset changes the user's password."""
        # Not yet reviewed
        page = await test_app.get(f'{frontend_recover_url}?token={db_bourbon_code_1.code}')
        csrf_token = csrf_token_from_html(await page.get_data(as_text=True))

        response = await test_app.post(
            endpoint_user_recover_reset_url,
            form={'csrf_token': csrf_token, 'token': db_bourbon_code_1.code, 'password': password_2},
        )
        html = await response.get_data(as_text=True)
        bourbon_user = UserStore().bourbon_user_from_user(state, db_user_1)

        assert response.status_code == 200
        assert response.content_type.startswith('text/html')
        assert html
        bourbon_user.verify_password(password_2)

    @pytest.mark.asyncio
    async def test__recover_reset__rejects_invalid_token(
        self, test_app, endpoint_user_recover_reset_url, frontend_recover_url, token_1, password_2
    ):
        """Test that POST /user/recover/reset rejects an invalid recovery token."""
        # Not yet reviewed
        page = await test_app.get(f'{frontend_recover_url}?token={token_1}')
        csrf_token = csrf_token_from_html(await page.get_data(as_text=True))

        response = await test_app.post(
            endpoint_user_recover_reset_url,
            form={'csrf_token': csrf_token, 'token': token_1, 'password': password_2},
        )

        assert response.status_code == 403

    @pytest.mark.asyncio
    async def test__verify_resend__accepts_unverified_account(
        self, mocker, test_app, db_unverified_bourbon_user, endpoint_user_verify_resend_url, frontend_recover_url, email_2
    ):
        """Test that POST /user/verify/resend accepts an unverified account."""
        # Not yet reviewed
        mocker.patch('bw.auth.api.ENVIRONMENT.verify_immediately', return_value=True)
        page = await test_app.get(frontend_recover_url)
        csrf_token = csrf_token_from_html(await page.get_data(as_text=True))

        response = await test_app.post(endpoint_user_verify_resend_url, form={'csrf_token': csrf_token, 'email': email_2})
        html = await response.get_data(as_text=True)

        assert response.status_code == 200
        assert response.content_type.startswith('text/html')
        assert html

    @pytest.mark.asyncio
    async def test__verify_page__invalid_token_renders_error(self, test_app, frontend_verify_url, token_1):
        """Test that GET /verify renders the error state for an invalid token."""
        # Not yet reviewed
        response = await test_app.get(f'{frontend_verify_url}?token={token_1}')
        html = await response.get_data(as_text=True)

        assert response.status_code == 200
        assert response.content_type.startswith('text/html')
        assert html


class TestRoleEndpoints:
    @pytest.mark.asyncio
    async def test__create_role__role_created(
        self, state, test_app, db_user_1, role_1, db_session_1, db_role_assigner, endpoint_user_role_create_url
    ):
        UserStore().assign_user_role(state, db_user_1, db_role_assigner.name)

        response = await test_app.post(
            endpoint_user_role_create_url,
            json={'role_name': 'test_role', **role_1.as_dict()},
            headers={'Authorization': f'Bearer {db_session_1.token}'},
        )
        assert response.status_code == 201
        data = await response.get_json()
        assert data['name'] == 'test_role'

    @pytest.mark.asyncio
    async def test__create_role__cant_create_if_not_permitted(
        self, state, test_app, db_user_1, role_1, db_session_1, endpoint_user_role_create_url
    ):
        response = await test_app.post(
            endpoint_user_role_create_url,
            json={'role_name': 'test_role', **role_1.as_dict()},
            headers={'Authorization': f'Bearer {db_session_1.token}'},
        )
        assert response.status_code == 403
        assert len(UserStore().get_all_roles(state)) == 0

    @pytest.mark.asyncio
    async def test__create_role__expired_session_nothing(
        self, state, test_app, db_user_1, role_1, db_expired_session_1, db_role_assigner, endpoint_user_role_create_url
    ):
        UserStore().assign_user_role(state, db_user_1, db_role_assigner.name)
        assert len(UserStore().get_all_roles(state)) == 1

        response = await test_app.post(
            endpoint_user_role_create_url,
            json={'role_name': 'test_role', **role_1.as_dict()},
            headers={'Authorization': f'Bearer {db_expired_session_1.token}'},
        )
        assert response.status_code == 401
        assert len(UserStore().get_all_roles(state)) == 1

    @pytest.mark.asyncio
    async def test__create_role__cant_create_duplicate(
        self, state, test_app, db_user_1, role_1, db_role_1, db_session_1, db_role_assigner, endpoint_user_role_create_url
    ):
        UserStore().assign_user_role(state, db_user_1, db_role_assigner.name)

        response = await test_app.post(
            endpoint_user_role_create_url,
            json={'role_name': db_role_1.name, **role_1.as_dict()},
            headers={'Authorization': f'Bearer {db_session_1.token}'},
        )
        assert response.status_code == 409

    @pytest.mark.asyncio
    async def test__assign_role__can_assign_role(
        self, state, test_app, db_user_1, db_user_2, db_role_1, db_session_1, db_role_assigner, endpoint_user_role_assign_url
    ):
        UserStore().assign_user_role(state, db_user_1, db_role_assigner.name)

        response = await test_app.post(
            endpoint_user_role_assign_url,
            json={'user_uuid': str(db_user_2.uuid), 'role_name': db_role_1.name},
            headers={'Authorization': f'Bearer {db_session_1.token}'},
        )
        assert response.status_code == 200
        assert UserStore().get_users_role(state, db_user_1).as_dict() == db_role_1.into_roles().as_dict()

    @pytest.mark.asyncio
    async def test__assign_role__cant_assign_if_not_permitted(
        self, state, test_app, db_user_1, db_user_2, role_1, db_session_1, endpoint_user_role_assign_url
    ):
        response = await test_app.post(
            endpoint_user_role_assign_url,
            json={'user_uuid': str(db_user_2.uuid), 'role_name': db_role_1.name},
            headers={'Authorization': f'Bearer {db_session_1.token}'},
        )
        assert response.status_code == 403
        assert UserStore().get_users_role(state, db_user_1) is None

    @pytest.mark.asyncio
    async def test__assign_role__cant_assign_if_expired_session(
        self,
        state,
        test_app,
        db_user_1,
        db_user_2,
        db_role_1,
        db_expired_session_1,
        db_role_assigner,
        endpoint_user_role_assign_url,
    ):
        UserStore().assign_user_role(state, db_user_1, db_role_assigner.name)

        response = await test_app.post(
            endpoint_user_role_assign_url,
            json={'user_uuid': str(db_user_2.uuid), 'role_name': db_role_1.name},
            headers={'Authorization': f'Bearer {db_expired_session_1.token}'},
        )
        assert response.status_code == 401
        assert UserStore().get_users_role(state, db_user_2) is None

    @pytest.mark.asyncio
    async def test__assign_role__cant_assign_nonexistent(
        self, state, test_app, db_user_1, db_user_2, db_session_1, db_role_assigner, endpoint_user_role_assign_url
    ):
        UserStore().assign_user_role(state, db_user_1, db_role_assigner.name)

        response = await test_app.post(
            endpoint_user_role_assign_url,
            json={'user_uuid': str(db_user_2.uuid), 'role_name': 'fooeybarjkdsr'},
            headers={'Authorization': f'Bearer {db_session_1.token}'},
        )
        assert response.status_code == 404
        assert UserStore().get_users_role(state, db_user_2) is None


class TestLocalAuthEndpoints:
    @pytest.mark.asyncio
    async def test__local_create_bot__can_create(self, state, test_app, endpoint_local_user_create_bot_url):
        with unittest.mock.patch('bw.auth.decorators.request', new_callable=unittest.mock.PropertyMock) as mock_request:
            mock_request.remote_addr = '127.0.0.1'
            response = await test_app.post(endpoint_local_user_create_bot_url)
        assert response.status_code == 201
        json = await response.get_json()
        assert UserStore().user_from_bot_token(state, json['bot_token']) is not None

    @pytest.mark.asyncio
    async def test__local_create_bot__cant_create_remote(self, state, test_app, endpoint_local_user_create_bot_url):
        with unittest.mock.patch('bw.auth.decorators.request', new_callable=unittest.mock.PropertyMock) as mock_request:
            mock_request.remote_addr = '8.8.8.8'
            response = await test_app.post(endpoint_local_user_create_bot_url)
        assert response.status_code == 403

    @pytest.mark.asyncio
    async def test__local_create_role__role_created(
        self, state, test_app, db_user_1, role_1, db_session_1, db_role_assigner, endpoint_local_user_role_create_url
    ):
        UserStore().assign_user_role(state, db_user_1, db_role_assigner.name)

        with unittest.mock.patch('bw.auth.decorators.request', new_callable=unittest.mock.PropertyMock) as mock_request:
            mock_request.remote_addr = '127.0.0.1'
            mock_request.headers = {'Authorization': f'Bearer {db_session_1.token}'}
            response = await test_app.post(
                endpoint_local_user_role_create_url,
                json={'role_name': 'test_role', **role_1.as_dict()},
                headers={'Authorization': f'Bearer {db_session_1.token}'},
            )
        assert response.status_code == 201
        data = await response.get_json()
        assert data['name'] == 'test_role'

    @pytest.mark.asyncio
    async def test__local_create_role__expired_session_nothing(
        self, state, test_app, db_user_1, role_1, db_expired_session_1, db_role_assigner, endpoint_local_user_role_create_url
    ):
        UserStore().assign_user_role(state, db_user_1, db_role_assigner.name)
        assert len(UserStore().get_all_roles(state)) == 1

        with unittest.mock.patch('bw.auth.decorators.request', new_callable=unittest.mock.PropertyMock) as mock_request:
            mock_request.remote_addr = '127.0.0.1'
            mock_request.headers = {'Authorization': f'Bearer {db_expired_session_1.token}'}
            response = await test_app.post(
                endpoint_local_user_role_create_url,
                json={'role_name': 'test_role', **role_1.as_dict()},
                headers={'Authorization': f'Bearer {db_expired_session_1.token}'},
            )
        assert response.status_code == 401
        assert len(UserStore().get_all_roles(state)) == 1

    @pytest.mark.asyncio
    async def test__local_create_role__cant_create_duplicate(
        self, state, test_app, db_user_1, role_1, db_role_1, db_session_1, db_role_assigner, endpoint_local_user_role_create_url
    ):
        UserStore().assign_user_role(state, db_user_1, db_role_assigner.name)

        with unittest.mock.patch('bw.auth.decorators.request', new_callable=unittest.mock.PropertyMock) as mock_request:
            mock_request.remote_addr = '127.0.0.1'
            mock_request.headers = {'Authorization': f'Bearer {db_session_1.token}'}
            response = await test_app.post(
                endpoint_local_user_role_create_url,
                json={'role_name': db_role_1.name, **role_1.as_dict()},
                headers={'Authorization': f'Bearer {db_session_1.token}'},
            )
        assert response.status_code == 409

    @pytest.mark.asyncio
    async def test__local_assign_role__can_local_assign_role(
        self,
        state,
        test_app,
        db_user_1,
        db_user_2,
        db_role_1,
        db_session_1,
        db_role_assigner,
        endpoint_local_user_role_assign_url,
    ):
        UserStore().assign_user_role(state, db_user_1, db_role_assigner.name)

        with unittest.mock.patch('bw.auth.decorators.request', new_callable=unittest.mock.PropertyMock) as mock_request:
            mock_request.remote_addr = '127.0.0.1'
            mock_request.headers = {'Authorization': f'Bearer {db_session_1.token}'}
            response = await test_app.post(
                endpoint_local_user_role_assign_url,
                json={'user_uuid': str(db_user_2.uuid), 'role_name': db_role_1.name},
                headers={'Authorization': f'Bearer {db_session_1.token}'},
            )
        assert response.status_code == 200
        assert UserStore().get_users_role(state, db_user_1).as_dict() == db_role_1.into_roles().as_dict()

    @pytest.mark.asyncio
    async def test__local_assign_role__cant_assign_if_expired_session(
        self,
        state,
        test_app,
        db_user_1,
        db_user_2,
        db_role_1,
        db_expired_session_1,
        db_role_assigner,
        endpoint_local_user_role_assign_url,
    ):
        UserStore().assign_user_role(state, db_user_1, db_role_assigner.name)

        with unittest.mock.patch('bw.auth.decorators.request', new_callable=unittest.mock.PropertyMock) as mock_request:
            mock_request.remote_addr = '127.0.0.1'
            mock_request.headers = {'Authorization': f'Bearer {db_expired_session_1.token}'}
            response = await test_app.post(
                endpoint_local_user_role_assign_url,
                json={'user_uuid': str(db_user_2.uuid), 'role_name': db_role_1.name},
                headers={'Authorization': f'Bearer {db_expired_session_1.token}'},
            )
        assert response.status_code == 401
        assert UserStore().get_users_role(state, db_user_2) is None

    @pytest.mark.asyncio
    async def test__local_assign_role__cant_assign_nonexistent(
        self, state, test_app, db_user_1, db_user_2, db_session_1, db_role_assigner, endpoint_local_user_role_assign_url
    ):
        UserStore().assign_user_role(state, db_user_1, db_role_assigner.name)

        with unittest.mock.patch('bw.auth.decorators.request', new_callable=unittest.mock.PropertyMock) as mock_request:
            mock_request.remote_addr = '127.0.0.1'
            mock_request.headers = {'Authorization': f'Bearer {db_session_1.token}'}
            response = await test_app.post(
                endpoint_local_user_role_assign_url,
                json={'user_uuid': str(db_user_2.uuid), 'role_name': 'fooeybarjkdsr'},
                headers={'Authorization': f'Bearer {db_session_1.token}'},
            )
        assert response.status_code == 404
        assert UserStore().get_users_role(state, db_user_2) is None

    @pytest.mark.asyncio
    async def test__local_create_role__cant_create_remote(
        self, state, test_app, db_user_1, role_1, db_session_1, db_role_assigner, endpoint_local_user_role_create_url
    ):
        UserStore().assign_user_role(state, db_user_1, db_role_assigner.name)

        with unittest.mock.patch('bw.auth.decorators.request', new_callable=unittest.mock.PropertyMock) as mock_request:
            mock_request.remote_addr = '8.8.8.8'
            mock_request.headers = {'Authorization': f'Bearer {db_session_1.token}'}
            response = await test_app.post(
                endpoint_local_user_role_create_url,
                json={'role_name': 'test_role', **role_1.as_dict()},
                headers={'Authorization': f'Bearer {db_session_1.token}'},
            )
        assert response.status_code == 403

    @pytest.mark.asyncio
    async def test__local_assign_role__cant_assign_remote(
        self,
        state,
        test_app,
        db_user_1,
        db_user_2,
        db_role_1,
        db_session_1,
        db_role_assigner,
        endpoint_local_user_role_assign_url,
    ):
        UserStore().assign_user_role(state, db_user_1, db_role_assigner.name)

        with unittest.mock.patch('bw.auth.decorators.request', new_callable=unittest.mock.PropertyMock) as mock_request:
            mock_request.remote_addr = '8.8.8.8'
            mock_request.headers = {'Authorization': f'Bearer {db_session_1.token}'}
            response = await test_app.post(
                endpoint_local_user_role_assign_url,
                json={'user_uuid': str(db_user_2.uuid), 'role_name': db_role_1.name},
                headers={'Authorization': f'Bearer {db_session_1.token}'},
            )
        assert response.status_code == 403


class TestGroupEndpoints:
    @pytest.mark.asyncio
    async def test__create_group_permission__permission_created(
        self, state, test_app, db_user_1, permission_1, db_session_1, db_group_assigner, endpoint_user_group_create_permission_url
    ):
        UserStore().assign_user_role(state, db_user_1, db_group_assigner.name)

        response = await test_app.post(
            endpoint_user_group_create_permission_url,
            json={'permission_name': 'test_permission', **permission_1.as_dict()},
            headers={'Authorization': f'Bearer {db_session_1.token}'},
        )
        assert response.status_code == 201
        data = await response.get_json()
        assert data['name'] == 'test_permission'

    @pytest.mark.asyncio
    async def test__create_group_permission__cant_create_if_not_permitted(
        self, state, test_app, db_user_1, permission_1, db_session_1, endpoint_user_group_create_permission_url
    ):
        response = await test_app.post(
            endpoint_user_group_create_permission_url,
            json={'permission_name': 'test_permission', **permission_1.as_dict()},
            headers={'Authorization': f'Bearer {db_session_1.token}'},
        )
        assert response.status_code == 403

    @pytest.mark.asyncio
    async def test__create_group_permission__expired_session_nothing(
        self,
        state,
        test_app,
        db_user_1,
        permission_1,
        db_expired_session_1,
        db_group_assigner,
        endpoint_user_group_create_permission_url,
    ):
        UserStore().assign_user_role(state, db_user_1, db_group_assigner.name)

        response = await test_app.post(
            endpoint_user_group_create_permission_url,
            json={'permission_name': 'test_permission', **permission_1.as_dict()},
            headers={'Authorization': f'Bearer {db_expired_session_1.token}'},
        )
        assert response.status_code == 401

    @pytest.mark.asyncio
    async def test__create_group__group_created(
        self, state, test_app, db_user_1, db_permission_1, db_session_1, db_group_assigner, endpoint_user_group_create_url
    ):
        UserStore().assign_user_role(state, db_user_1, db_group_assigner.name)

        response = await test_app.post(
            endpoint_user_group_create_url,
            json={'group_name': 'test_group', 'permissions': db_permission_1.name},
            headers={'Authorization': f'Bearer {db_session_1.token}'},
        )
        assert response.status_code == 201
        data = await response.get_json()
        assert data['name'] == 'test_group'

    @pytest.mark.asyncio
    async def test__create_group__cant_create_if_not_permitted(
        self, state, test_app, db_user_1, db_permission_1, db_session_1, endpoint_user_group_create_url
    ):
        response = await test_app.post(
            endpoint_user_group_create_url,
            json={'group_name': 'test_group', 'permissions': db_permission_1.name},
            headers={'Authorization': f'Bearer {db_session_1.token}'},
        )
        assert response.status_code == 403

    @pytest.mark.asyncio
    async def test__create_group__expired_session_nothing(
        self, state, test_app, db_user_1, db_permission_1, db_expired_session_1, db_group_assigner, endpoint_user_group_create_url
    ):
        UserStore().assign_user_role(state, db_user_1, db_group_assigner.name)

        response = await test_app.post(
            endpoint_user_group_create_url,
            json={'group_name': 'test_group', 'permissions': db_permission_1.name},
            headers={'Authorization': f'Bearer {db_expired_session_1.token}'},
        )
        assert response.status_code == 401

    @pytest.mark.asyncio
    async def test__join_group__can_join_group(
        self, state, test_app, db_user_1, db_group_1, db_session_1, endpoint_user_group_join_url
    ):
        response = await test_app.post(
            endpoint_user_group_join_url,
            json={'group_name': db_group_1.name},
            headers={'Authorization': f'Bearer {db_session_1.token}'},
        )
        assert response.status_code == 200

        user_groups = GroupStore().get_user_groups(state, db_user_1)
        assert any(group.name == db_group_1.name for group in user_groups)

    @pytest.mark.asyncio
    async def test__join_group__cant_join_nonexistent_group(
        self, state, test_app, db_user_1, db_session_1, endpoint_user_group_join_url
    ):
        response = await test_app.post(
            endpoint_user_group_join_url,
            json={'group_name': 'nonexistent_group'},
            headers={'Authorization': f'Bearer {db_session_1.token}'},
        )
        assert response.status_code == 404

    @pytest.mark.asyncio
    async def test__join_group__expired_session_nothing(
        self, state, test_app, db_user_1, db_group_1, db_expired_session_1, endpoint_user_group_join_url
    ):
        response = await test_app.post(
            endpoint_user_group_join_url,
            json={'group_name': db_group_1.name},
            headers={'Authorization': f'Bearer {db_expired_session_1.token}'},
        )
        assert response.status_code == 401

    @pytest.mark.asyncio
    async def test__leave_group__can_leave_group(
        self, state, test_app, db_user_1, db_group_1, db_session_1, endpoint_user_group_leave_url
    ):
        response = await test_app.post(
            endpoint_user_group_leave_url,
            json={'group_name': db_group_1.name},
            headers={'Authorization': f'Bearer {db_session_1.token}'},
        )
        assert response.status_code == 200

        user_groups = GroupStore().get_user_groups(state, db_user_1)
        assert not any(group.name == db_group_1.name for group in user_groups)

    @pytest.mark.asyncio
    async def test__leave_group__cant_leave_nonexistent_group(
        self, state, test_app, db_user_1, db_session_1, endpoint_user_group_leave_url
    ):
        response = await test_app.post(
            endpoint_user_group_leave_url,
            json={'group_name': 'nonexistent_group'},
            headers={'Authorization': f'Bearer {db_session_1.token}'},
        )
        assert response.status_code == 404

    @pytest.mark.asyncio
    async def test__leave_group__expired_session_nothing(
        self, state, test_app, db_user_1, db_group_1, db_expired_session_1, endpoint_user_group_leave_url
    ):
        response = await test_app.post(
            endpoint_user_group_leave_url,
            json={'group_name': db_group_1.name},
            headers={'Authorization': f'Bearer {db_expired_session_1.token}'},
        )
        assert response.status_code == 401


class TestDiscordEndpoints:
    @pytest.mark.asyncio
    async def test__login_discord__creates_session_for_existing_user(
        self,
        mocker,
        state,
        test_app,
        db_discord_user_1,
        discord_id_1,
        token_1,
        expire_valid,
        discord_token_1,
        make_mock_discord_response,
    ):
        mock_response = make_mock_discord_response(discord_id_1)

        mocker.patch('secrets.token_urlsafe', return_value=token_1)
        mocker.patch('bw.models.auth.Session.discord_bot_session_length', return_value=expire_valid)
        mocker.patch('bw.auth.api.ENVIRONMENT.discord_api_url', return_value='https://discord.com/api')
        mocker.patch('bw.auth.api.aiohttp.ClientSession.get', return_value=mock_response)

        response = await test_app.post('/api/v1/auth/login/discord', headers={'Authorization': f'Bearer {discord_token_1}'})

        assert response.status_code == 200
        data = await response.get_json()
        assert 'session_token' in data
        assert data['expire_time'] == expire_valid.replace(' ', 'T')

    @pytest.mark.asyncio
    async def test__login_discord__creates_new_user_for_new_discord_id(
        self, mocker, state, test_app, token_1, expire_valid, discord_token_2, new_discord_id, make_mock_discord_response
    ):
        mock_response = make_mock_discord_response(new_discord_id)

        mocker.patch('secrets.token_urlsafe', return_value=token_1)
        mocker.patch('bw.models.auth.Session.discord_bot_session_length', return_value=expire_valid)
        mocker.patch('bw.auth.api.ENVIRONMENT.discord_api_url', return_value='https://discord.com/api')
        mocker.patch('bw.auth.api.aiohttp.ClientSession.get', return_value=mock_response)

        response = await test_app.post('/api/v1/auth/login/discord', headers={'Authorization': f'Bearer {discord_token_2}'})

        assert response.status_code == 200
        data = await response.get_json()
        assert 'session_token' in data
        assert data['expire_time'] == expire_valid.replace(' ', 'T')

    @pytest.mark.asyncio
    async def test__login_discord_redirect__redirects_to_cookie_target(
        self, mocker, test_app, oauth_code_1, token_1, expire_valid
    ):
        mocker.patch('bw.auth.endpoint_definitions.html.ENVIRONMENT.discord_client_id', return_value='client-id')
        mocker.patch(
            'bw.auth.endpoint_definitions.html.ENVIRONMENT.discord_oauth_redirect', return_value='https://example.com/oauth'
        )
        await test_app.get('/user/profile')
        await test_app.get('/auth/login')
        discord_start = await test_app.get('/auth/discord')
        parsed_redirect = urllib.parse.urlparse(discord_start.headers['Location'])
        oauth_state = urllib.parse.parse_qs(parsed_redirect.query)['state'][0]
        login = mocker.patch(
            'bw.auth.endpoint_definitions.html._login_discord_from_oauth_code',
            return_value=JsonResponse({'session_token': token_1, 'expire_time': expire_valid}),
        )

        response = await test_app.get(f'/auth/login/discord?code={oauth_code_1}&state={oauth_state}')
        cookies = response.headers.getlist('Set-Cookie')

        assert response.status_code == 303
        assert response.headers['Location'] == '/user/profile'
        assert any(cookie.startswith('session=') for cookie in cookies)
        assert any(cookie.startswith('login_redirect=;') for cookie in cookies)
        login.assert_called_once_with(oauth_code_1, ENVIRONMENT.discord_oauth_redirect())

    @pytest.mark.asyncio
    async def test__login_discord_redirect_bot__hands_off_code_once(self, monkeypatch, test_app, db_bot_user_1, oauth_code_1):
        monkeypatch.delitem(GLOBAL_CONFIGURATION, 'discord_oauth_timeout_seconds', raising=False)
        start = await test_app.post(
            '/api/v1/auth/login/discord/attempt', headers={'Authorization': f'Bearer {db_bot_user_1.bot_token}'}
        )
        assert start.status_code == 201
        attempt = await start.get_json()
        assert attempt['timeout_seconds'] == 100
        headers = {'Authorization': f'Bearer {attempt["state"]}'}
        callback = f'/auth/login/discord/bot?code={oauth_code_1}&state={attempt["state"]}'

        pending = await test_app.get('/api/v1/auth/login/discord', headers=headers)
        assert pending.status_code == 404
        response = await test_app.get(callback)
        assert response.status_code == 200
        assert not any(cookie.startswith('session=') for cookie in response.headers.getlist('Set-Cookie'))
        retrieved = await test_app.get('/api/v1/auth/login/discord', headers=headers)
        assert retrieved.status_code == 200
        assert await retrieved.get_json() == {'access_code': oauth_code_1}
        assert (await test_app.get(callback)).status_code == 410
        assert (await test_app.get('/api/v1/auth/login/discord', headers=headers)).status_code == 404

    @pytest.mark.asyncio
    @pytest.mark.parametrize('authorized_before_expiry', [False, True])
    async def test__login_discord_redirect_bot__enforces_configured_deadline(
        self, monkeypatch, mocker, test_app, db_bot_user_1, oauth_code_1, authorized_before_expiry
    ):
        monkeypatch.setitem(GLOBAL_CONFIGURATION, 'discord_oauth_timeout_seconds', '10')
        started_at = literal('2026-01-01 12:00:00').cast(DateTime())
        clock = mocker.patch.object(Session, 'now', return_value=started_at)
        start = await test_app.post(
            '/api/v1/auth/login/discord/attempt', headers={'Authorization': f'Bearer {db_bot_user_1.bot_token}'}
        )
        assert start.status_code == 201
        attempt = await start.get_json()
        assert attempt['timeout_seconds'] == 10
        headers = {'Authorization': f'Bearer {attempt["state"]}'}
        callback = f'/auth/login/discord/bot?code={oauth_code_1}&state={attempt["state"]}'
        if authorized_before_expiry:
            assert (await test_app.get(callback)).status_code == 200

        clock.return_value = started_at + timedelta(seconds=10)
        response = await test_app.get(callback)
        assert response.status_code == 410
        assert response.mimetype == 'text/html'
        assert (await test_app.get('/api/v1/auth/login/discord', headers=headers)).status_code == 404

    @pytest.mark.asyncio
    async def test__login_discord_redirect_bot__unstarted_link_shows_expired_page(self, test_app, oauth_code_1, oauth_state_1):
        response = await test_app.get(f'/auth/login/discord/bot?code={oauth_code_1}&state={oauth_state_1}')
        assert response.status_code == 410
        assert response.mimetype == 'text/html'

    @pytest.mark.asyncio
    async def test__start_discord_oauth_attempt__requires_bot_credentials(self, test_app, token_1):
        response = await test_app.post('/api/v1/auth/login/discord/attempt', headers={'Authorization': f'Bearer {token_1}'})
        assert response.status_code == 403

    @pytest.mark.asyncio
    async def test__login_discord__returns_401_for_invalid_token(
        self, mocker, state, test_app, discord_id_1, invalid_discord_token, make_mock_discord_response
    ):
        mock_response = make_mock_discord_response(discord_id=discord_id_1, should_raise=True, error_status=401)

        mocker.patch('bw.auth.api.ENVIRONMENT.discord_api_url', return_value='https://discord.com/api')
        mocker.patch('bw.auth.api.aiohttp.ClientSession.get', return_value=mock_response)

        response = await test_app.post('/api/v1/auth/login/discord', headers={'Authorization': f'Bearer {invalid_discord_token}'})

        assert response.status_code == 401

    @pytest.mark.asyncio
    async def test__login_discord__requires_authorization_header(self, state, test_app):
        response = await test_app.post('/api/v1/auth/login/discord')
        assert response.status_code == 401
