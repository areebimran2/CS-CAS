"""The signed-in user's profile, preferences and security changes, each security change confirmed by SMS."""
from functools import partial
from typing import Dict, Optional

from django.core.cache import cache
from django.db import transaction
from phonenumber_field.phonenumber import PhoneNumber
from two_factor.plugins.phonenumber.models import PhoneDevice
from two_factor.utils import default_device

from common.enums import AuthPurpose, FXMode
from common.exceptions import DuplicateError, VerificationStepError
from common.services import update_instance
from myauth.models import User, UserPreference
from myauth.services.otp import generate_cached_code, verify_cached_code
from myauth.services.password import validate_user_password
from myauth.services.session import end_session
from myauth.services.verification import (
    PHONE_CHANGE_CACHE_KEY,
    PHONE_CHANGE_NEW_AWAITING,
    PHONE_CHANGE_OLD_VERIFIED,
    PHONE_CHANGE_WINDOW,
)


@transaction.atomic
def get_profile(user: User) -> User:
    """The user, with their preferences (created if missing, for users made outside create_user)."""
    UserPreference.objects.get_or_create(user=user)
    return user


def fx_mode_for(user: User, requested: Optional[FXMode]) -> str:
    """The FX mode the user asked for, or else their preference (manual without one)."""
    if requested:
        return requested
    return UserPreference.objects.filter(user=user).values_list('fx_mode', flat=True).first() or FXMode.MANUAL


@transaction.atomic
def update_user_profile(user: User, changes: dict) -> User:
    """Apply a partial update. `preferences`, if given, changes only the preferences it lists."""
    changes = dict(changes)
    if preferences := changes.pop('preferences', None):
        preference_row, _ = UserPreference.objects.get_or_create(user=user)
        update_instance(preference_row, preferences)
    return update_instance(user, changes)


def send_secure_sms(user: User, purpose: AuthPurpose) -> Dict[str, str]:
    """Sends a code by SMS to the user's phone, to confirm the security change `purpose`."""
    generate_cached_code(user.phone, purpose, user)
    return {'message': 'SMS sent to registered phone number'}


def verify_old_phone_number(user: User, passcode: str) -> Dict[str, str]:
    """Changing the phone number, step 1: confirm the current number with a code sent to it."""
    verify_cached_code(user, AuthPurpose.VERIFY_OLD_PHONE, passcode)
    cache.set(PHONE_CHANGE_CACHE_KEY.format(id=user.id), {'status': PHONE_CHANGE_OLD_VERIFIED}, PHONE_CHANGE_WINDOW)
    return {'message': 'Old phone number verified'}


def initiate_phone_change(user: User, new_phone: str) -> Dict[str, str]:
    """Changing the phone number, step 2: send a code to the new number."""
    key_phone_change = PHONE_CHANGE_CACHE_KEY.format(id=user.id)
    if (cache.get(key_phone_change) or {}).get('status') != PHONE_CHANGE_OLD_VERIFIED:
        raise VerificationStepError(detail='Verify the current phone number first.')
    if User.objects.filter(phone=new_phone).exclude(id=user.id).exists():
        raise DuplicateError(detail='Another user has this phone number.',
                             errors=[{'field': 'phone', 'message': 'Already in use'}])

    generate_cached_code(PhoneNumber.from_string(new_phone), AuthPurpose.VERIFY_NEW_PHONE, user)
    cache.set(key_phone_change, {'status': PHONE_CHANGE_NEW_AWAITING, 'number': new_phone}, PHONE_CHANGE_WINDOW)
    return {'message': 'OTP sent to new phone number'}


@transaction.atomic
def complete_phone_change(user: User, passcode: str) -> Dict[str, str]:
    """Changing the phone number, step 3: confirm the new number with its code, and save it."""
    key_phone_change = PHONE_CHANGE_CACHE_KEY.format(id=user.id)
    phone_change = cache.get(key_phone_change) or {}
    if phone_change.get('status') != PHONE_CHANGE_NEW_AWAITING:
        raise VerificationStepError(detail='Verify the current phone number and request a code for the new one '
                                           'first.')

    verify_cached_code(user, AuthPurpose.VERIFY_NEW_PHONE, passcode)

    device = PhoneDevice.objects.filter(user=user, number=user.phone).first()
    user.phone = phone_change['number']
    user.save()
    if device:
        device.number = phone_change['number']
        device.save()
    cache.delete(key_phone_change)  # only once saved, so a failed save can be retried from this step
    return {'message': 'New phone number verified, phone number updated'}


@transaction.atomic
def change_user_password(user: User, password: str, passcode: str) -> Dict[str, str]:
    """Changes the password and ends the session, so the user signs in again with the new one."""
    validate_user_password(password, user=user)
    verify_cached_code(user, AuthPurpose.CHANGE_PASSWORD, passcode)
    user.set_password(password)
    user.save()
    transaction.on_commit(partial(end_session, user.id))
    return {'message': 'Password changed successfully'}


@transaction.atomic
def change_user_email(user: User, email: str, passcode: str) -> Dict[str, str]:
    verify_cached_code(user, AuthPurpose.CHANGE_EMAIL, passcode)
    user.email = email
    user.save()
    return {'message': 'Email changed successfully'}


@transaction.atomic
def change_user_tfa_method(user: User, method: str, passcode: str) -> Dict[str, str]:
    """Switches between SMS and an authenticator app. The old device is removed; the user sets up the new one."""
    # TODO: guide the user through setting up the new method's device
    verify_cached_code(user, AuthPurpose.CHANGE_TFA_METHOD, passcode)
    if device := default_device(user):
        device.delete()
    user.twofa_method = method
    user.save()
    return {'message': 'TFA method changed successfully'}
