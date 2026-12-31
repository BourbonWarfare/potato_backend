import functools
import inspect
import logging
from collections.abc import Awaitable, Callable
from contextlib import contextmanager
from typing import Any

from quart import request

from bw.auth.api import AuthApi
from bw.auth.group import GroupStore
from bw.auth.session import SessionStore
from bw.auth.user import UserStore
from bw.auth.utils import session_token_from_bearer, session_token_from_cookie
from bw.auth.validators import validate_local, validate_session
from bw.error import (
    CannotDetermineSession,
    CsrfTokenDoesntMatch,
    NeedsAuthenticatedSession,
    NonLocalIpAccessingLocalOnlyAddress,
    NotEnoughPermissions,
    SessionExpired,
    StateDoesntMatch,
)
from bw.models.auth import User
from bw.response import WebResponse
from bw.state import State
from bw.web_utils import accept_parameters, hide_parameters

logger = logging.getLogger('bw.auth')


def with_token(func):
    """
    ### Add the session token to the function arguments

    **Raises:**
    - `CannotDetermineSession`: If the request is malformed such that we can't determine session.

    **Example:**
    ```python
    @with_token
    def my_view(token, ...):
        ...
    ```
    """

    @functools.wraps(func)
    def wrapper(**kwargs):
        auth = request.headers.get('Authorization')
        if auth is None:
            logger.warning("'Session Token' not present in header")
            raise CannotDetermineSession()

        bearer_header = 'Bearer '
        if not auth.startswith(bearer_header):
            logger.warning("'Session Token' does not start with 'Bearer '")
            raise CannotDetermineSession()

        session_token = auth[len(bearer_header) :]  # Remove 'Bearer ' prefix
        if inspect.iscoroutinefunction(func):

            async def afnc():
                return await func(token=session_token, **kwargs)

            return afnc()
        else:
            return func(token=session_token, **kwargs)

    return hide_parameters(wrapper, func, 'token')


def require_local(func):
    """
    ### Restrict access to local network requests

    Restricts access to the decorated function to requests originating from the local network only.

    **Raises:**
    - `NonLocalIpAccessingLocalOnlyAddress`: If the request is not from a local IP address.

    **Example:**
    ```python
    @require_local
    def my_view(...):
        ...
    ```
    """

    @contextmanager
    def _validate_local():
        try:
            validate_local(request.remote_addr)
        except NonLocalIpAccessingLocalOnlyAddress as err:
            logger.warning(f'Non-local API called from abroad: {err}')
            raise
        yield

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        with _validate_local():
            if inspect.iscoroutinefunction(func):

                async def afnc():
                    return await func(*args, **kwargs)

                return afnc()
            else:
                return func(*args, **kwargs)

    # Injects nothing, so the wrapped signature is already correct
    return wrapper


def require_session(
    func: Callable[..., Awaitable[WebResponse]] | None = None,
    /,
    *,
    require_authenticated: bool = True,
    require_user: bool = True,
    pass_session_token: bool = False,
    bearer_only: bool = False,
):
    def _session_token() -> str:
        if bearer_only:
            return session_token_from_bearer(request.headers)
        try:
            session_token = session_token_from_cookie(AuthApi())
        except CannotDetermineSession:
            session_token = session_token_from_bearer(request.headers)
        return session_token

    def _session_user() -> User:
        session_token = _session_token()
        validate_session(State.state, session_token, require_authentication=require_authenticated)
        return SessionStore().get_user_from_session_token(State.state, session_token=session_token)

    def _kwargs() -> dict[str, Any]:
        kwargs = {}
        if require_user:
            kwargs['session_user'] = _session_user()
        if pass_session_token:
            kwargs['session_token'] = _session_token()
        return kwargs

    injected: list[str] = []
    if require_user:
        injected.append('session_user')
    if pass_session_token:
        injected.append('session_token')

    def decorator(func):
        if inspect.iscoroutinefunction(func):

            @functools.wraps(func)
            async def wrapper(*args, **kwargs):
                return await func(*args, **_kwargs(), **kwargs)

        else:

            @functools.wraps(func)
            def wrapper(*args, **kwargs):
                return func(*args, **_kwargs(), **kwargs)

        return hide_parameters(wrapper, func, *injected)

    if callable(func):
        return decorator(func)

    return decorator


def with_default_session(func):
    """
    ### Start an unauthenticated session with this request

    Ensures a session is created for this user by starting an unauthenticated one if none are found
    in the cookie

    **Example:**
    ```python
    @with_default_session
    def my_view(session_token: str, ...):
        ...
    ```
    """

    @contextmanager
    def _session_token():
        session_token: str | None = None
        try:
            session_token = session_token_from_cookie(AuthApi())
        except CannotDetermineSession:
            pass

        if not session_token:
            try:
                session_token = session_token_from_bearer(headers=request.headers)
            except CannotDetermineSession:
                pass

        try:
            if not session_token:
                raise NeedsAuthenticatedSession()

            validate_session(State.state, session_token, require_authentication=False)
        except SessionExpired, NeedsAuthenticatedSession:
            session = SessionStore().start_unauthenticated_session(State.state)
            session_token = session['session_token']

        yield session_token

    @functools.wraps(func)
    def wrapper(**kwargs):
        with _session_token() as session_token:
            if inspect.iscoroutinefunction(func):

                async def afnc():
                    return await func(session_token=session_token, **kwargs)

                return afnc()
            else:
                return func(session_token=session_token, **kwargs)

    return hide_parameters(wrapper, func, 'session_token')


def require_group_permission(*required_permissions: str):
    """
    ### Require group permissions

    Decorator factory that enforces group-based permissions for the decorated function.

    **Raises:**
    - `NotEnoughPermissions`: If any required permission is missing from the user's group permissions.

    **Example:**
    ```python
    @require_group_permission(Permissions.can_upload_mission, Permissions.can_test_mission)
    def my_view(session_token, ...):
        ...
    ```
    """

    @contextmanager
    def _validate_permissions(session_user: User):
        permissions = GroupStore().get_all_permissions_user_has(State.state, session_user)
        for permission in required_permissions:
            if not permissions.has(permission):
                logger.warning(f'User {session_user.id} does not have required permission: {permission}')
                raise NotEnoughPermissions()
        yield

    def decorator(func):
        @functools.wraps(func)
        def wrapper(session_user: User, **kwargs):
            with _validate_permissions(session_user):
                if inspect.iscoroutinefunction(func):

                    async def afnc():
                        return await func(session_user=session_user, **kwargs)

                    return afnc()
                else:
                    return func(session_user=session_user, **kwargs)

        # Passes session_user through unchanged, so the wrapped signature is already correct
        return wrapper

    return decorator


def require_user_role(*required_roles: str):
    """
    ### Require user roles

    Decorator factory that enforces role-based permissions for the decorated function.

    **Raises:**
    - `NotEnoughPermissions`: If the user has no role, or their role is missing any required role.

    **Example:**
    ```python
    @require_user_role(Roles.can_manage_server)
    def my_view(session_user, ...):
        ...
    ```
    """

    @contextmanager
    def _validate_roles(session_user: User):
        user_role = UserStore().get_users_role(State.state, session_user)
        if user_role is None:
            logger.warning(f'User {session_user.id} does not have a role assigned')
            raise NotEnoughPermissions()
        for role in required_roles:
            if not user_role.has(role):
                logger.warning(f'User {session_user.id} does not have required role: {role}')
                raise NotEnoughPermissions()
        yield

    def decorator(func):
        @functools.wraps(func)
        def wrapper(session_user: User, **kwargs):
            with _validate_roles(session_user):
                if inspect.iscoroutinefunction(func):

                    async def afnc():
                        return await func(session_user=session_user, **kwargs)

                    return afnc()
                else:
                    return func(session_user=session_user, **kwargs)

        # Passes session_user through unchanged, so the wrapped signature is already correct
        return wrapper

    return decorator


def verify_session_state(func: Callable | None = None):
    def decorator(func):
        @contextmanager
        def _session_state():
            session_token: str = ''
            try:
                session_token = session_token_from_cookie(AuthApi())
            except CannotDetermineSession:
                pass

            if not session_token:
                try:
                    session_token = session_token_from_bearer(headers=request.headers)
                except CannotDetermineSession:
                    pass

            try:
                if not session_token:
                    logger.error('Cannot extact token from form when required')
                    raise NeedsAuthenticatedSession()

                validate_session(State.state, session_token)
            except SessionExpired, NeedsAuthenticatedSession:
                pass

            yield SessionStore().get_state(State.state, session_token)

        @functools.wraps(func)
        async def wrapper(**kwargs):
            with _session_state() as secure_state:
                sent_state = request.args.get('state')
                if sent_state != secure_state:
                    logger.error('Possible CSRF attempt, state mismatch')
                    raise StateDoesntMatch()

            if inspect.iscoroutinefunction(func):
                return await func(**kwargs)
            else:
                return func(**kwargs)

        # Reads state from the query string, not from kwargs, so the wrapped signature is already correct
        return wrapper

    if callable(func):
        return decorator(func)
    return decorator


def verify_csrf_from_form(func: Callable | None = None, /, *, form_id: str = 'csrf_token'):
    def decorator(func):
        @contextmanager
        def _session_csrf():
            session_token: str = ''
            try:
                session_token = session_token_from_cookie(AuthApi())
            except CannotDetermineSession:
                pass

            if not session_token:
                try:
                    session_token = session_token_from_bearer(headers=request.headers)
                except CannotDetermineSession:
                    pass

            try:
                if not session_token:
                    logger.error('Cannot extact token from form when required')
                    raise NeedsAuthenticatedSession()

                validate_session(State.state, session_token)
            except SessionExpired, NeedsAuthenticatedSession:
                pass

            yield SessionStore().get_csrf_token(State.state, session_token)

        @functools.wraps(func)
        async def wrapper(**kwargs):
            with _session_csrf() as csrf_token:
                form_token = (await request.form).get(form_id, '')
                if form_token != csrf_token:
                    logger.error('Possible CSRF attempt, tokens mismatch')
                    raise CsrfTokenDoesntMatch()

            if form_id in kwargs:
                kwargs.pop(form_id)
            if inspect.iscoroutinefunction(func):
                return await func(**kwargs)
            else:
                return func(**kwargs)

        # form_endpoint merges the whole form into kwargs, including the CSRF token this wrapper strips out
        return accept_parameters(wrapper, func, form_id)

    if callable(func):
        return decorator(func)
    return decorator
