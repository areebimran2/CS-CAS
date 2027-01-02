import uuid
from datetime import datetime
from typing import Optional

from django.conf import settings
from ninja import Schema
from pydantic import Field, model_validator

from common import realtime
from common.schemas import NonEmptyStr, OptionalStr
from realtime.schemas.events import PersonOut

RESOURCE = Field(description='`cabin:{sailing_id}:{cabin_id}`, `cabin_map:{map_id}` or `discount:{discount_id}`')


# -- Requests
class LockIn(Schema):
    resource: NonEmptyStr = RESOURCE
    reason: OptionalStr = Field(default=None, description='What the holder is doing, e.g. "Editing prices"')


class LockResourceIn(Schema):
    resource: NonEmptyStr = RESOURCE


class LockQuery(Schema):
    sailing_id: Optional[uuid.UUID] = Field(default=None, description='The locks on the cabins of this sailing')
    resource: Optional[str] = Field(default=None, description='The lock on this, if it has one')

    @model_validator(mode='after')
    def one_of_them(self):
        if (self.sailing_id is None) == (self.resource is None):
            raise ValueError('Send sailing_id or resource')
        return self


# -- Responses
class LockOut(Schema):
    resource: str
    held_by: PersonOut
    since: datetime
    expires_at: datetime = Field(description='Unless the holder sends a heartbeat before then')
    reason: Optional[str]
    heartbeat_seconds: int = Field(description='How often the holder sends a heartbeat')

    @staticmethod
    def resolve_held_by(lock, context):
        """The holder's name only for users with `lock.view_names`; the others see "Someone is editing"."""
        return realtime.as_seen(lock['held_by'], context['request'].auth.has_perm('lock.view_names'))

    @staticmethod
    def resolve_heartbeat_seconds(lock):
        return settings.LOCK_HEARTBEAT_SECONDS
