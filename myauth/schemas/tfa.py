from ninja import Schema

from common.schemas import NonEmptyStr
from myauth.schemas.security import Passcode

# Second-factor requests. `id` is the verification context id from /api/auth/login.


class TFASetupTOTPIn(Schema):
    id: NonEmptyStr


class TFASetupTOTPOut(Schema):
    id: str
    otpauth_url: str


class TFAConfirmTOTPIn(Schema):
    id: NonEmptyStr
    url: NonEmptyStr
    passcode: Passcode


class TFASetupSMSIn(Schema):
    id: NonEmptyStr


class TFAConfirmOut(Schema):
    id: str
    message: str


class TFAVerifyIn(Schema):
    id: NonEmptyStr
    passcode: Passcode
