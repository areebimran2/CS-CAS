"""Signed-in sessions: the latest refresh token of each user, kept in the cache."""
import secrets
from typing import Optional

from django.core.cache import cache
from django.utils import timezone
from ninja_jwt.tokens import Token

from myauth.models import User

SESSION_USER_CACHE_KEY = 'session:user:{id}'
SESSION_IDLE_WINDOW = 7 * 24 * 3600  # For remembered sessions, idle timeout after 7 days
SESSION_TIMEOUT = 3600  # For non-remembered sessions, timed out after 1 hour of inactivity


def set_user_session(user: User, token: Token, remember_me: bool, old: Optional[Token] = None) -> None:
    """
    Records `token` as the user's current session and adds the user and session ids to it. With `old`, the refresh
    token being rotated, the session keeps its id; otherwise a new session starts.
    """
    if old:
        if str(user.id) != old['uid']:
            raise ValueError('The old token belongs to another user')
        session_id = old['sid']
    else:
        session_id = f'session.{secrets.token_urlsafe(16)}'

    # TODO: To allow several sessions per user, key sessions by session id and keep a set of them per user (or keep a
    #   "user version" that a password change increments). For now only the latest session is kept.
    context = {
        'session_id': session_id,
        'jti': token['jti'],
        'remember_me': remember_me,
    }

    remaining = max(0, token['exp'] - timezone.now().timestamp())  # seconds until the token expires
    cache.set(SESSION_USER_CACHE_KEY.format(id=user.id), context,
              remaining if remember_me else min(SESSION_TIMEOUT, remaining))

    token['uid'] = str(user.id)
    token['sid'] = session_id


def end_session(user_id) -> None:
    """Ends the user's session, so their refresh token stops working. Access tokens last until they expire."""
    cache.delete(SESSION_USER_CACHE_KEY.format(id=user_id))


def refresh_cookie_max_age(token: Token, remember_me: bool) -> Optional[int]:
    """
    How long the refresh cookie lasts: for remembered sessions, until the token expires (at most the idle window);
    otherwise None, a browser-session cookie.
    """
    if not remember_me:
        return None
    remaining = max(0, token['exp'] - timezone.now().timestamp())
    return int(max(0, min(remaining, SESSION_IDLE_WINDOW) - 60))  # small expiry safety margin
