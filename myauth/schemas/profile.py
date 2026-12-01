from typing import List, Optional

from django.contrib.auth import get_user_model
from ninja import ModelSchema, Schema
from pydantic import Field

from common.enums import FXMode, TFAMethod
from common.permissions import PERMISSIONS
from common.schemas import NonEmptyStr, OptionalStr
from myadmin.schemas.users import RoleRef
from myauth.models import UserPreference


class Preferences(ModelSchema):
    """
    The user's notification and display preferences (fields.html A2 and N). The same shape is sent and returned.
    Every field is optional so a profile update can change only some of them.
    """
    fx_mode: Optional[FXMode] = None

    class Meta:
        model = UserPreference
        fields = ['opt_in_enabled', 'notify_cabin_avail', 'notify_flash_sale', 'notify_release_request']
        fields_optional = '__all__'


class ProfileIn(Schema):
    """Sent as a partial update: only the fields given change, and `preferences` may list only some of them."""
    first_name: NonEmptyStr
    middle_name: OptionalStr = None
    last_name: NonEmptyStr
    designation: NonEmptyStr
    preferences: Preferences


class ProfileOut(ModelSchema):
    preferences: Preferences
    twofa_method: Optional[TFAMethod]
    role: Optional[RoleRef]
    permissions: List[str] = Field(description='The permission keys the user has, so clients can show only what they '
                                               'may use')

    class Meta:
        model = get_user_model()
        fields = ['id', 'first_name', 'middle_name', 'last_name', 'designation', 'email', 'phone', 'twofa_enabled']
        fields_optional = ['middle_name']

    @staticmethod
    def resolve_phone(obj):
        return str(obj.phone)

    @staticmethod
    def resolve_role(obj):
        return next(iter(obj.roles.all()), None)

    @staticmethod
    def resolve_permissions(obj):
        return sorted(key for key in PERMISSIONS if obj.has_perm(key))
