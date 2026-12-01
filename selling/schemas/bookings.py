import uuid
from datetime import datetime
from typing import Annotated, Any, Dict, Literal, Optional, Union

from ninja import FilterSchema, Schema
from pydantic import Field

from common.enums import BookingStatus, CancellationChargeType, Occupancy, SalesChannel
from common.schemas import Money, NonEmptyStr, OptionalStr

# -- Requests

AcknowledgedPolicy = Literal[True]  # fields.html I3: "Acknowledge Policy. Must be ticked"


class BookingFromHoldIn(Schema):
    """Converts one of the signed-in user's active holds into a booking."""
    mode: Literal['from_hold']
    hold_id: uuid.UUID
    occupancy: Occupancy
    cancellation_policy_id: uuid.UUID = Field(description='The policy shown to the client; it decides any later '
                                                          'cancellation charge')
    acknowledge_policy: AcknowledgedPolicy
    notes: OptionalStr = None


class DirectBookingIn(Schema):
    """Books a free cabin without holding it first."""
    mode: Literal['direct']
    sailing_id: uuid.UUID
    cabin_id: uuid.UUID
    uc_ref: NonEmptyStr
    occupancy: Occupancy
    cancellation_policy_id: uuid.UUID = Field(description='The policy shown to the client; it decides any later '
                                                          'cancellation charge')
    acknowledge_policy: AcknowledgedPolicy
    notes: OptionalStr = None


BookingIn = Annotated[Union[BookingFromHoldIn, DirectBookingIn], Field(discriminator='mode')]


class BookingFilter(FilterSchema):
    sailing_id: Optional[uuid.UUID] = None
    cabin_id: Optional[uuid.UUID] = None
    user_id: Optional[uuid.UUID] = Field(default=None, description='The seller')
    status: Optional[BookingStatus] = None
    uc_ref: Optional[str] = None


class CancellationIn(Schema):
    charge: Money = Field(description='The cancellation amount the seller entered (fields.html I4); must match the '
                                      'quote')
    reason: OptionalStr = None


# -- Responses

class BookingCancellationOut(Schema):
    cancelled_at: datetime
    cancelled_by_id: Optional[uuid.UUID]
    charge: Money
    reason: Optional[str]


class BookingOut(Schema):
    id: uuid.UUID
    sailing_id: uuid.UUID
    cabin_id: uuid.UUID
    user_id: uuid.UUID
    hold_id: Optional[uuid.UUID] = Field(description='The hold this booking converted; None when booked directly')
    uc_ref: str
    status: BookingStatus
    channel: Literal[SalesChannel.B2B, SalesChannel.B2C] = Field(description='From the UC Ref\'s Zoho deal')
    occupancy: Occupancy
    cancellation_policy_id: uuid.UUID
    notes: Optional[str]
    snapshot: Dict[str, Any] = Field(
        description='At the time of booking: the pricing inputs (base, custom costs, margin, discount, FX mode) '
                    'and the cancellation policy\'s tiers',
    )
    cancellation: Optional[BookingCancellationOut] = Field(description='None unless cancelled')
    created_at: datetime


class CancellationQuoteOut(Schema):
    booking_id: uuid.UUID
    cancellation_policy_id: uuid.UUID
    tier_id: uuid.UUID
    days_out: int
    charge_type: CancellationChargeType
    charge: Money
    calculation: Dict[str, Any] = Field(description='The inputs and steps of the tier calculation, for the audit log')
    clamped: bool = Field(description='The charge was limited to the booking total')
