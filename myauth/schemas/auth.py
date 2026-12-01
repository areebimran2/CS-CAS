from typing import Optional

from ninja import Schema
from pydantic import EmailStr

from common.schemas import NonEmptyStr


# Login endpoint schemas
class MethodOut(Schema):
    name: str
    type: str

    @staticmethod
    def resolve_type(obj):
        return obj.__class__.__name__


class LoginIn(Schema):
    email: EmailStr
    password: NonEmptyStr
    remember_me: bool = False


class LoginOut(Schema):
    id: str
    method: Optional[MethodOut] = None


class TokenOut(Schema):
    access: str


class ForgotPasswordIn(Schema):
    email: EmailStr


class ResetPasswordIn(Schema):
    id: NonEmptyStr
    token: NonEmptyStr
    password: NonEmptyStr

