import uuid
from datetime import datetime
from typing import Annotated, Optional

from django.db.models import Q
from django.utils import timezone
from ninja import FilterSchema, Schema
from ninja.filter_schema import FilterLookup
from pydantic import Field

from common.enums import HoldStatus, ReleaseRequestStatus
from common.schemas import NonEmptyStr, OptionalStr

# -- Requests


class HoldIn(Schema):
    sailing_id: uuid.UUID
    cabin_id: uuid.UUID
    uc_ref: NonEmptyStr
    notes: OptionalStr = None
    expires_at: Optional[datetime] = Field(
        default=None,
        description='Replaces the expiry the reserve settings give. Needs `selling.override_hold_expiry`',
    )


class HoldFilter(FilterSchema):
    sailing_id: Optional[uuid.UUID] = None
    cabin_id: Optional[uuid.UUID] = None
    user_id: Optional[uuid.UUID] = Field(default=None, description='The holder')
    status: Optional[HoldStatus] = Field(default=None, description=(
        'As reported: an active hold past its expiry counts as expired'))
    uc_ref: Optional[str] = None

    def filter_status(self, value):
        """Match the status each hold reports (Hold.current_status), not only the one stored."""
        if value is None:
            return Q()
        overdue = Q(status=HoldStatus.ACTIVE, expires_at__lte=timezone.now())
        if value == HoldStatus.ACTIVE:
            return Q(status=HoldStatus.ACTIVE) & ~overdue
        if value == HoldStatus.EXPIRED:
            return Q(status=HoldStatus.EXPIRED) | overdue
        return Q(status=value)


class ReleaseRequestFilter(FilterSchema):
    hold_id: Optional[uuid.UUID] = None
    holder_id: Annotated[Optional[uuid.UUID], FilterLookup('hold__user_id')] = Field(
        default=None, description='Requests against this user\'s holds')
    requested_by_id: Optional[uuid.UUID] = None
    status: Optional[ReleaseRequestStatus] = None


# -- Responses

class HoldOut(Schema):
    id: uuid.UUID
    sailing_id: uuid.UUID
    cabin_id: uuid.UUID
    user_id: uuid.UUID = Field(description='The holder')
    uc_ref: str
    status: HoldStatus = Field(description='An active hold past its expiry is reported as expired')
    notes: Optional[str]
    expires_at: datetime
    extension_count: int
    created_at: datetime

    @staticmethod
    def resolve_status(hold):
        return hold.current_status


class ReleaseRequestOut(Schema):
    id: uuid.UUID
    hold_id: uuid.UUID
    requested_by_id: uuid.UUID
    reason: Optional[str]
    status: ReleaseRequestStatus
    decided_by_id: Optional[uuid.UUID]
    decided_at: Optional[datetime]
    created_at: datetime
