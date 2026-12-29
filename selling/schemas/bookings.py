import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Dict, Literal, Optional, Union

from ninja import FilterSchema, Schema
from pydantic import Field
from pydantic_extra_types.currency_code import Currency

from common.enums import BookingStatus, CancellationChargeType, FXMode, Occupancy, SalesChannel
from common.schemas import Money, NonEmptyStr, OptionalStr

# -- Requests

AcknowledgedPolicy = Literal[True]  # fields.html I3: "Acknowledge Policy. Must be ticked"
SaleChannel = Literal[SalesChannel.B2B, SalesChannel.B2C]  # a deal is either B2B or B2C


class BookingTermsIn(Schema):
    """What every booking is sold on (fields.html I3), however the cabin is chosen."""
    occupancy: Occupancy
    channel: SaleChannel = Field(description=(
        'The UC Ref\'s channel, which decides the margin, discount and floor. Prefilled from '
        '`POST /api/zoho/fetch-by-uc-ref`'))
    cancellation_policy_id: uuid.UUID = Field(description='The policy shown to the client; it decides any later '
                                                          'cancellation charge')
    acknowledge_policy: AcknowledgedPolicy
    notes: OptionalStr = None
    fx_mode: Optional[FXMode] = Field(default=None, description='Defaults to the user\'s preference')
    display_currency: Optional[Currency] = Field(default=None, description=(
        'The currency the price was shown in. Recorded in the snapshot; the booking stays in the price\'s currency'))


class BookingFromHoldIn(BookingTermsIn):
    """Converts a live hold into a booking, with the hold's UC Ref."""
    mode: Literal['from_hold']
    hold_id: uuid.UUID


class DirectBookingIn(BookingTermsIn):
    """Books a cabin nobody holds, without holding it first."""
    mode: Literal['direct']
    sailing_id: uuid.UUID
    cabin_id: uuid.UUID
    uc_ref: NonEmptyStr


BookingIn = Annotated[Union[BookingFromHoldIn, DirectBookingIn], Field(discriminator='mode')]


class BookingFilter(FilterSchema):
    sailing_id: Optional[uuid.UUID] = None
    cabin_id: Optional[uuid.UUID] = None
    user_id: Optional[uuid.UUID] = Field(default=None, description='The seller')
    status: Optional[BookingStatus] = None
    uc_ref: Optional[str] = None


class CancellationIn(Schema):
    charge: Money = Field(description=(
        'The cancellation amount the seller entered (fields.html I4), confirming the quote\'s charge: the same amount '
        'to 2 decimal places, in the booking\'s currency'))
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
    channel: SaleChannel = Field(description='From the UC Ref\'s Zoho deal')
    occupancy: Occupancy
    cancellation_policy_id: uuid.UUID
    notes: Optional[str]
    total: Money = Field(description='The final sale price at the time of booking, in the price\'s own currency')
    snapshot: Dict[str, Any] = Field(description=(
        'At the time of booking: `pricing` (base, custom costs, CoS, margin, discount, floor and final sale for the '
        'booked occupancy and channel, and how it was shown in the display currency), `fx_mode`, and '
        '`cancellation_policy` (its tiers as the client acknowledged them)'))
    cancellation: Optional[BookingCancellationOut] = Field(description='None unless cancelled')
    created_at: datetime

    @staticmethod
    def resolve_total(booking):
        pricing = booking.snapshot['pricing']
        return {'amount': pricing['final'], 'currency': pricing['currency']}

    @staticmethod
    def resolve_cancellation(booking):
        if booking.cancelled_at is None:
            return None
        return {'cancelled_at': booking.cancelled_at, 'cancelled_by_id': booking.cancelled_by_id,
                'charge': {'amount': booking.cancellation_charge, 'currency': booking.cancellation_currency},
                'reason': booking.cancellation_reason}


class CancellationTierOut(Schema):
    """A tier of the cancellation policy as the client acknowledged it when booking."""
    min_days: int
    max_days: int
    charge_type: CancellationChargeType
    value: Decimal = Field(description='Percent charge types use 0..1; a fixed amount is in the booking\'s currency')


class CancellationQuoteOut(Schema):
    """The charge for cancelling today (spec2 7), and how it is made up. Amounts are in the booking's currency."""
    booking_id: uuid.UUID
    policy_name: str
    days_out: int = Field(description='Whole days from today to departure')
    tier: CancellationTierOut = Field(description='The tier covering the days out; the highest also covers any beyond')
    total: Money = Field(description='The booking\'s total')
    cos: Money = Field(description='The booking\'s cost of sale')
    non_refundable_services: Money = Field(description=(
        'The booking\'s custom costs, charged in full when the policy has non-refundable services; otherwise 0'))
    tier_charge: Money = Field(description='What the tier charges: a share of the total or cost of sale, or a fixed '
                                           'amount')
    charge: Money = Field(description='Non-refundable services plus the tier charge, limited to the total')
    clamped: bool = Field(description='The charge was limited to the booking\'s total')
