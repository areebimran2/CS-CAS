"""Signing in, refreshing and ending sessions, and resetting a forgotten password."""
import hashlib
from datetime import timedelta
from functools import partial
from typing import Any, Dict, Optional

from django.conf import settings
from django.contrib.auth import authenticate
from django.contrib.auth.tokens import default_token_generator
from django.core.cache import cache
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from ninja_jwt.exceptions import TokenError
from ninja_jwt.tokens import RefreshToken
from two_factor.utils import default_device

from common.exceptions import InvalidCredentialsError, NotAuthenticatedError, VerificationFailedError
from myauth.models import User
from myauth.services.password import RESET_TOKEN_CACHE_KEY, RESET_TOKEN_WINDOW, validate_user_password
from myauth.services.session import end_session, refresh_cookie_max_age, set_user_session
from myauth.services.verification import (
    clear_verification_context,
    get_context_or_session,
    get_user,
    set_verification_context,
)


def authenticate_user(email: str, password: str, remember_me: bool = False) -> Dict[str, Any]:
    """
    Checks the email and password, and starts a verification context for the second factor. Returns the context id
    and the user's 2FA device (None if they haven't set one up).
    """
    user: Optional[User] = authenticate(username=email, password=password)
    if user is None:
        raise InvalidCredentialsError(errors=[{'field': 'email'}, {'field': 'password'}])

    device = default_device(user)
    context_id = set_verification_context(user, add_context={
        'device_id': device.persistent_id if device else None,
        'remember_me': remember_me,
    })
    return {'id': context_id, 'method': device}


def _parse_refresh_token(cookie: str) -> RefreshToken:
    try:
        return RefreshToken(cookie)
    except TokenError as exc:
        raise NotAuthenticatedError(detail=f'Invalid refresh token: {exc}')


def logout_user(cookie: Optional[str]) -> Dict[str, str]:
    """Ends the session of the refresh token's user. The caller deletes the refresh cookie."""
    if cookie:
        try:
            token = RefreshToken(cookie)
        except TokenError:
            token = None  # an invalid or expired token has no session to end
        if token is not None:
            end_session(token['uid'])
    return {'message': 'Signed out.'}


def refresh_session(cookie: Optional[str]) -> Dict[str, Any]:
    """
    Rotates the refresh token. Returns the new access token, plus the new refresh token and how long its cookie
    lasts, for the caller to set the cookie.
    """
    if not cookie:
        raise NotAuthenticatedError(detail='No refresh token cookie was sent.')

    token = _parse_refresh_token(cookie)
    session = get_context_or_session(token['uid'])

    if token['jti'] != session.get('jti') or token['sid'] != session.get('session_id'):
        # May want to log these events for security auditing
        reason = 'old token reused' if token['jti'] != session.get('jti') else 'old session'
        raise NotAuthenticatedError(detail=f'The refresh token does not match the current session: {reason}.')

    user = get_user(token['uid'])
    new_token = RefreshToken.for_user(user)
    remaining = max(0, token['exp'] - timezone.now().timestamp())
    new_token.set_exp(from_time=timezone.now(), lifetime=timedelta(seconds=remaining))  # keep the original expiry

    remember_me = session.get('remember_me', False)
    set_user_session(user, new_token, remember_me, old=token)  # keeps the session id

    return {'access': str(new_token.access_token), 'refresh': new_token,
            'cookie_max_age': refresh_cookie_max_age(new_token, remember_me)}


def initiate_password_reset(email: str) -> Dict[str, str]:
    """
    Emails a password reset token if an account has this email. The response is the same either way, so it doesn't
    reveal which emails have accounts.
    """
    user = User.objects.filter(email=email).first()

    key_reset_password = RESET_TOKEN_CACHE_KEY.format(id=user.id) if user else None
    # A link sent in the last 15 minutes isn't sent again. The response is the same, so it reveals nothing either.
    if user and not cache.get(key_reset_password):
        token = default_token_generator.make_token(user)
        cache.set(key_reset_password, hashlib.sha256(token.encode('utf-8')).hexdigest(), RESET_TOKEN_WINDOW)
        context_id = set_verification_context(user)

        # For now the context id and token are sent in the email body. In production, send a link to the frontend's
        # reset page that carries them.
        send_mail(
            subject='Password reset request',
            message=f'Use these to reset your password:\nVERIFICATION CONTEXT: {context_id}\nTOKEN: {token}',
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
        )

    return {'message': 'If an account with that email exists, a password reset link has been sent.'}


@transaction.atomic
def complete_password_reset(context_id: str, token: str, password: str) -> Dict[str, str]:
    """Checks the reset token from the email and sets the new password."""
    context = get_context_or_session(context_id)
    user = get_user(context.get('user_id'))

    key_reset_password = RESET_TOKEN_CACHE_KEY.format(id=user.id)
    cached_hash = cache.get(key_reset_password)
    token_hash = hashlib.sha256(token.encode('utf-8')).hexdigest()

    if cached_hash is None or cached_hash != token_hash or not default_token_generator.check_token(user, token):
        raise VerificationFailedError(detail='The password reset token is invalid or has expired.',
                                      errors=[{'field': 'token', 'message': 'Invalid or expired token'}])

    validate_user_password(password, user=user)
    user.set_password(password)
    user.save()

    cache.delete(key_reset_password)
    clear_verification_context(context_id, user)
    transaction.on_commit(partial(end_session, user.id))  # sign out wherever the old password was used
    return {'message': 'Password has been reset successfully'}
