import uuid
from datetime import datetime
from typing import Optional

from ninja import Schema
from pydantic import Field

from common.enums import CabinAvailability


class HoldAvailabilityOut(Schema):
    id: uuid.UUID
    user_id: uuid.UUID = Field(description='The holder: someone else\'s hold can be asked to be released')
    uc_ref: str
    expires_at: datetime


class BookingAvailabilityOut(Schema):
    id: uuid.UUID
    user_id: uuid.UUID
    uc_ref: str


class CabinAvailabilityOut(Schema):
    cabin_id: uuid.UUID
    status: CabinAvailability
    hold: Optional[HoldAvailabilityOut] = None
    booking: Optional[BookingAvailabilityOut] = None
