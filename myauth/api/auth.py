from django.conf import settings
from ninja import Router

from common.access import public
from common.schemas import MessageOut
from myauth.api.cookies import response_with_session, response_without_session
from myauth.schemas import ForgotPasswordIn, LoginIn, LoginOut, ResetPasswordIn, TokenOut
from myauth.services import auth as service

router = Router(tags=['A1. Login / 2FA / Forgotten Password'])


@router.post('/login', response=LoginOut)
@public
def login(request, payload: LoginIn):
    """
    Checks the email and password, and starts a verification context for the second factor. Returns the context id
    and the user's 2FA device, if they have one.

    Without a device, the user sets one up next (SMS by default; see the 2FA endpoints). With one, they verify a code:
    SMS codes are sent through `/api/auth/2fa/sms/send`, and TOTP codes come from their authenticator app.

    **Note**: this doesn't start a session. The session starts once the second factor is verified.
    """
    return service.authenticate_user(payload.email, payload.password, payload.remember_me)


@router.post('/logout', response=MessageOut)
@public
def logout(request):
    """
    Ends the session and deletes the refresh token cookie.
    """
    return response_without_session(service.logout_user(request.COOKIES.get(settings.REFRESH_COOKIE_KEY)))


@router.post('/refresh', response=TokenOut)
@public
def refresh(request):
    """
    Returns a new access token for the refresh token in the cookie, and rotates the refresh token.
    """
    return response_with_session(service.refresh_session(request.COOKIES.get(settings.REFRESH_COOKIE_KEY)))


@router.post('/password/forgot', response=MessageOut)
@public
def forgot_password(request, payload: ForgotPasswordIn):
    """
    Emails a password reset token if an account has this email. The response doesn't reveal whether it does.
    """
    return service.initiate_password_reset(payload.email)


@router.post('/password/reset', response=MessageOut)
@public
def reset_password(request, payload: ResetPasswordIn):
    """
    Sets a new password, using the verification context id and token from the reset email.
    """
    return service.complete_password_reset(payload.id, payload.token, payload.password)
