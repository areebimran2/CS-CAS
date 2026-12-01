"""Verification contexts: who is part-way through signing in or resetting a password, kept in the cache."""
import secrets
from typing import Any, Dict, Optional

from django.core.cache import cache

from common.exceptions import NotAuthenticatedError, VerificationFailedError
from myauth.models import User
from myauth.services.session import SESSION_USER_CACHE_KEY

VERIFICATION_CONTEXT_CACHE_KEY = 'verification:context:{id}'
VERIFICATION_USER_CACHE_KEY = 'verification:user:{id}'
VERIFICATION_WINDOW = 600  # 10 minutes

PHONE_CHANGE_CACHE_KEY = 'phone-change:{id}'
PHONE_CHANGE_OLD_VERIFIED = 'old-verified'
PHONE_CHANGE_NEW_AWAITING = 'new-awaiting-verification'
PHONE_CHANGE_WINDOW = 300  # 5 minutes


def set_verification_context(user: User, add_context: Optional[Dict[str, Any]] = None) -> str:
    """
    Starts a verification context for the user, replacing any earlier one, and returns its id for the client.
    `add_context` stores more details with it, such as the device id and remember_me.
    """
    context_id = f'verif.{secrets.token_urlsafe(16)}'
    user_cache_key = VERIFICATION_USER_CACHE_KEY.format(id=user.id)

    # A user has one verification context at a time
    if existing_id := cache.get(user_cache_key):
        cache.delete(VERIFICATION_CONTEXT_CACHE_KEY.format(id=existing_id))

    context = {'user_id': user.id, **(add_context or {})}
    cache.set_many({VERIFICATION_CONTEXT_CACHE_KEY.format(id=context_id): context, user_cache_key: context_id},
                   VERIFICATION_WINDOW)
    return context_id


def clear_verification_context(context_id: str, user: User) -> None:
    cache.delete_many([VERIFICATION_CONTEXT_CACHE_KEY.format(id=context_id),
                       VERIFICATION_USER_CACHE_KEY.format(id=user.id)])


def get_context_or_session(cache_id: str) -> Dict[str, Any]:
    """
    Returns a verification context (for an id starting "verif.") or the session of the user with that id. Raises 401
    if it doesn't exist or has expired.
    """
    if cache_id.startswith('verif'):
        data = cache.get(VERIFICATION_CONTEXT_CACHE_KEY.format(id=cache_id))
        if data is None:
            raise VerificationFailedError(detail='The verification context is invalid or has expired; sign in again.')
    else:
        data = cache.get(SESSION_USER_CACHE_KEY.format(id=cache_id))
        if data is None:
            raise NotAuthenticatedError(detail='The session is invalid or has expired; sign in again.')
    return data


def get_user(user_id) -> User:
    """The user a context, session or token belongs to. Raises 401 if they no longer exist."""
    user = User.objects.filter(id=user_id).first()
    if user is None:
        raise NotAuthenticatedError(detail='The user no longer exists.')
    return user
