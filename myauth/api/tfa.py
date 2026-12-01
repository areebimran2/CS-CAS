from ninja import Router

from common.access import public
from myauth.api.cookies import response_with_session
from myauth.schemas import (
    TFAConfirmOut,
    TFAConfirmTOTPIn,
    TFASetupSMSIn,
    TFASetupTOTPIn,
    TFASetupTOTPOut,
    TFAVerifyIn,
    TokenOut,
)
from myauth.services import tfa as service

router = Router(tags=['A1. Login / 2FA / Forgotten Password'])


@router.post('/totp/setup', response=TFASetupTOTPOut)
@public
def setup_tfa_totp(request, payload: TFASetupTOTPIn):
    """
    Starts setting up an authenticator app: returns an otpauth:// URI for the client to show as a QR code.
    """
    return service.setup_totp(payload.id)


@router.post('/totp/confirm', response=TFAConfirmOut)
@public
def confirm_tfa_totp(request, payload: TFAConfirmTOTPIn):
    """
    Finishes setting up an authenticator app by checking a code from it. Returns a new verification context id.
    """
    return service.confirm_totp(payload.id, payload.url, payload.passcode)


@router.post('/sms/send', response=TFAConfirmOut)
@public
def send_2fa_sms(request, payload: TFASetupSMSIn):
    """
    Sends a sign-in code by SMS to the user's phone. The first time, this sets up their phone device and returns a
    new verification context id; use the returned id to verify.
    """
    return service.send_sms_otp(payload.id)


@router.post('/verify', response=TokenOut)
@public
def verify_2fa(request, payload: TFAVerifyIn):
    """
    Checks the sign-in code and starts the session: returns an access token and sets the refresh token cookie.
    """
    return response_with_session(service.verify_2fa_and_create_session(payload.id, payload.passcode))
