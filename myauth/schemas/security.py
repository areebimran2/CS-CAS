from typing import Annotated

from ninja import Schema
from pydantic import EmailStr, Field, StringConstraints, model_validator
from pydantic_extra_types.phone_numbers import PhoneNumber

from common.enums import AuthPurpose, TFAMethod
from common.exceptions import ValidationFailedError
from common.schemas import NonEmptyStr

Passcode = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r'^\d{6,8}$')]
"""A one-time passcode: 6 to 8 digits."""

# Requests for the signed-in user's security changes, each confirmed with an SMS passcode


class SecuritySmsIn(Schema):
    purpose: AuthPurpose = Field(description='The change the passcode will confirm')


class PasscodeIn(Schema):
    passcode: Passcode


class ChangePhoneIn(Schema):
    phone: PhoneNumber


class ChangePasswordIn(Schema):
    passcode: Passcode
    password: NonEmptyStr
    confirm: NonEmptyStr

    @model_validator(mode='after')
    def passwords_match(self):
        if self.password != self.confirm:
            raise ValidationFailedError(
                detail='The password and its confirmation do not match',
                errors=[{'field': 'confirm', 'message': 'Does not match the password'}],
            )
        return self


class ChangeEmailIn(Schema):
    passcode: Passcode
    email: EmailStr


class ChangeTFAMethodIn(Schema):
    passcode: Passcode
    method: TFAMethod
