"""Setting up and verifying the second factor (an SMS phone device or an authenticator app) when signing in."""
import base64
import binascii
from typing import Any, Dict

import pyotp
from django.db import transaction
from django_otp.models import Device
from django_otp.plugins.otp_totp.models import TOTPDevice
from ninja_jwt.tokens import RefreshToken
from two_factor.plugins.phonenumber.models import PhoneDevice

from common.enums import TFAMethod, UnAuthPurpose
from common.exceptions import TwoFactorSetupError, ValidationFailedError, VerificationFailedError
from myauth.services.otp import generate_cached_challenge, verify_cached_otp
from myauth.services.session import refresh_cookie_max_age, set_user_session
from myauth.services.verification import (
    clear_verification_context,
    get_context_or_session,
    get_user,
    set_verification_context,
)

PURPOSE = UnAuthPurpose.LOGIN


def _check_totp_setup_allowed(user, context) -> None:
    if not user.twofa_enabled or user.twofa_method != TFAMethod.TOTP:
        raise TwoFactorSetupError(detail='The user does not have two-factor sign-in by authenticator app.')
    if context.get('device_id') is not None:
        raise TwoFactorSetupError(detail='The user already has a two-factor device.')


def setup_totp(context_id: str) -> Dict[str, str]:
    """
    Starts setting up an authenticator app: generates a secret and returns its otpauth:// URI, for the client to show
    as a QR code. Nothing is saved until confirm_totp.
    """
    context = get_context_or_session(context_id)
    user = get_user(context.get('user_id'))
    _check_totp_setup_allowed(user, context)

    secret = pyotp.random_base32()
    otp_uri = pyotp.totp.TOTP(secret).provisioning_uri(name=user.email, issuer_name='cscas-api')
    return {'id': context_id, 'otpauth_url': otp_uri}


@transaction.atomic
def confirm_totp(context_id: str, url: str, passcode: str) -> Dict[str, str]:
    """
    Finishes setting up an authenticator app: checks a code against the secret in `url`, saves the device, and
    returns a new context id that carries it.
    """
    context = get_context_or_session(context_id)
    user = get_user(context.get('user_id'))
    _check_totp_setup_allowed(user, context)

    try:
        otp = pyotp.parse_uri(url)
        key = binascii.hexlify(base64.b32decode(otp.secret, casefold=True)).decode('utf-8')
    except (ValueError, binascii.Error):
        raise ValidationFailedError(detail='The OTP URL is not a valid otpauth:// URI.',
                                    errors=[{'field': 'url', 'message': 'Not a valid OTP URL'}])
    if user.email != otp.name:
        raise ValidationFailedError(detail='The OTP URL does not belong to this user.',
                                    errors=[{'field': 'url', 'message': 'OTP URL does not match the user\'s email'}])

    if not pyotp.TOTP(otp.secret).verify(passcode):
        raise VerificationFailedError(detail='Invalid authenticator code.',
                                      errors=[{'field': 'passcode', 'message': 'Invalid code'}])

    device = TOTPDevice.objects.create(user=user, name='default', key=key)

    new_context_id = set_verification_context(user, add_context={
        'device_id': device.persistent_id, 'remember_me': context.get('remember_me', False),
    })
    return {'id': new_context_id, 'message': 'TOTP device confirmed'}


@transaction.atomic
def send_sms_otp(context_id: str) -> Dict[str, str]:
    """
    Sends a sign-in code by SMS. The first time, this also creates the user's phone device and returns a new context
    id that carries it; use that id to verify.
    """
    context = get_context_or_session(context_id)
    user = get_user(context.get('user_id'))
    active_device = Device.from_persistent_id(context['device_id']) if context.get('device_id') else None

    if not user.twofa_enabled or user.twofa_method != TFAMethod.SMS:
        raise TwoFactorSetupError(detail='The user does not have two-factor sign-in by SMS.')
    if isinstance(active_device, TOTPDevice):
        raise TwoFactorSetupError(detail='The user\'s two-factor device is an authenticator app, not a phone.')

    device, created = PhoneDevice.objects.get_or_create(user=user, number=user.phone,
                                                        defaults={'name': 'default', 'confirmed': False})
    result_context_id = context_id
    if created:
        result_context_id = set_verification_context(user, add_context={
            'device_id': device.persistent_id, 'remember_me': context.get('remember_me', False),
        })

    transaction.on_commit(lambda: generate_cached_challenge(device, PURPOSE, result_context_id))
    return {'id': result_context_id, 'message': 'SMS sent to registered phone number'}


@transaction.atomic
def verify_2fa_and_create_session(context_id: str, passcode: str) -> Dict[str, Any]:
    """
    Checks the sign-in code and starts the session. Returns the access token, plus the refresh token and how long its
    cookie lasts, for the caller to set the cookie.
    """
    context = get_context_or_session(context_id)
    user = get_user(context.get('user_id'))

    if context.get('device_id'):
        device = Device.from_persistent_id(context['device_id'])
    elif user.twofa_method == TFAMethod.SMS:
        # A phone device created by send_sms_otp but not yet confirmed. (An authenticator app is confirmed when it's
        # set up, so it always has a device id in the context.)
        device = PhoneDevice.objects.filter(user=user, number=user.phone).first()
    else:
        device = None

    if device is None or device.user != user:
        raise VerificationFailedError(detail='The two-factor device is missing or does not belong to the user.')

    verify_cached_otp(device, context_id, PURPOSE, passcode)

    if not device.confirmed:
        device.confirmed = True
        device.save()

    clear_verification_context(context_id, user)

    refresh = RefreshToken.for_user(user)
    remember_me = context.get('remember_me', False)
    set_user_session(user, refresh, remember_me)
    return {'access': str(refresh.access_token), 'refresh': refresh,
            'cookie_max_age': refresh_cookie_max_age(refresh, remember_me)}
