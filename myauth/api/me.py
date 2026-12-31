from ninja import PatchDict, Router

from common.access import authenticated
from common.schemas import MessageOut
from myauth.schemas import (
    ChangeEmailIn,
    ChangePasswordIn,
    ChangePhoneIn,
    ChangeTFAMethodIn,
    PasscodeIn,
    ProfileIn,
    ProfileOut,
    SecuritySmsIn,
)
from myauth.services import profile as service

router = Router(tags=['A2. My Profile'])


@router.get('', response=ProfileOut)
@authenticated
def get_my_profile(request):
    """
    Returns the signed-in user's profile and preferences.
    """
    return service.get_profile(request.auth)


@router.put('', response=ProfileOut)
@authenticated
def update_my_profile(request, payload: PatchDict[ProfileIn]):
    """
    Updates the signed-in user's profile. Only the fields sent are changed, including within `preferences`. Email,
    phone, password and 2FA method are changed through their own confirmed endpoints below.

    In `preferences`, `notify_cabin_avail`, `notify_flash_sale` and `notify_release_request` choose which events the
    user is told about, by email and browser push. `opt_in_enabled` is "Enable Browser Push": turned on by
    `POST /api/me/push-subscriptions`, and off here to stop push to every browser while keeping them subscribed.
    """
    return service.update_user_profile(request.auth, payload)


@router.post('/security/sms/send', response=MessageOut)
@authenticated
def send_security_sms(request, payload: SecuritySmsIn):
    """
    Sends a code by SMS to the signed-in user's phone, to confirm one of the security changes below (`purpose`).
    """
    return service.send_secure_sms(request.auth, payload.purpose)


@router.post('/phone/verify-old', response=MessageOut)
@authenticated
def verify_old_phone(request, payload: PasscodeIn):
    """
    Changing the phone number, step 1: confirms the current number with a code sent for `verify-old-phone`.
    """
    return service.verify_old_phone_number(request.auth, payload.passcode)


@router.post('/phone/change', response=MessageOut)
@authenticated
def change_phone(request, payload: ChangePhoneIn):
    """
    Changing the phone number, step 2: sends a code to the new number.
    """
    return service.initiate_phone_change(request.auth, payload.phone)


@router.post('/phone/verify-new', response=MessageOut)
@authenticated
def verify_new_phone(request, payload: PasscodeIn):
    """
    Changing the phone number, step 3: confirms the new number with its code and saves it.
    """
    return service.complete_phone_change(request.auth, payload.passcode)


@router.post('/password/change', response=MessageOut)
@authenticated
def change_password(request, payload: ChangePasswordIn):
    """
    Changes the signed-in user's password, confirmed with a code sent for `change-password`.
    """
    return service.change_user_password(request.auth, payload.password, payload.passcode)


@router.post('/email/change', response=MessageOut)
@authenticated
def change_email(request, payload: ChangeEmailIn):
    """
    Changes the signed-in user's email, confirmed with a code sent for `change-email`.
    """
    return service.change_user_email(request.auth, payload.email, payload.passcode)


@router.post('/tfa-method/change', response=MessageOut)
@authenticated
def change_tfa_method(request, payload: ChangeTFAMethodIn):
    """
    Switches the signed-in user's two-factor method (SMS or authenticator app), confirmed with a code sent for
    `change-tfa-method`. The old device is removed; the new one is set up at the next sign-in.
    """
    return service.change_user_tfa_method(request.auth, payload.method, payload.passcode)
