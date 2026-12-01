import uuid
from typing import Annotated, Optional

from django.contrib.auth import get_user_model
from ninja import FilterSchema, ModelSchema, Schema
from ninja.filter_schema import FilterLookup
from pydantic import EmailStr, model_validator
from pydantic_extra_types.phone_numbers import PhoneNumber

from common.enums import UserStatus
from common.exceptions import ValidationFailedError
from common.schemas import NonEmptyStr, OptionalStr
from myadmin.models import Role


class UserIn(Schema):
    first_name: NonEmptyStr
    middle_name: OptionalStr = None
    last_name: NonEmptyStr
    designation: NonEmptyStr
    email: EmailStr
    phone: PhoneNumber
    password: NonEmptyStr
    role_id: uuid.UUID

    @model_validator(mode='after')
    def validate_role(self):
        # role_id is None only in partial updates (PatchDict) that don't change the role
        if self.role_id is not None and not Role.objects.filter(id=self.role_id).exists():
            raise ValidationFailedError(errors=[{'field': 'role_id', 'message': 'No role with this id'}])
        return self


class UserFilter(FilterSchema):
    status: Optional[UserStatus] = None
    role_id: Annotated[Optional[uuid.UUID], FilterLookup('roles__id')] = None
    search: Annotated[Optional[str], FilterLookup(['first_name__icontains', 'last_name__icontains',
                                                   'email__icontains'])] = None


class RoleRef(ModelSchema):
    class Meta:
        model = Role
        fields = ['id', 'name']


class UserOut(ModelSchema):
    role: Optional[RoleRef]  # every user has one role (fields.html B1); None only for users made outside the API
    status: UserStatus

    class Meta:
        model = get_user_model()
        fields = ['id', 'first_name', 'middle_name', 'last_name', 'designation', 'email', 'phone']

    @staticmethod
    def resolve_role(obj):
        return next(iter(obj.roles.all()), None)  # uses the list's prefetch

    @staticmethod
    def resolve_phone(obj):
        return str(obj.phone)
