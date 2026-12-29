import uuid
from typing import Optional

from django.shortcuts import get_object_or_404
from ninja import Header, Query, Router
from ninja_extra import paginate
from ninja_extra.schemas import NinjaPaginationResponseSchema

from common.access import requires
from selling.models import Booking
from selling.schemas import (
    BookingFilter,
    BookingIn,
    BookingOut,
    CancellationIn,
    CancellationQuoteOut,
)
from selling.services import bookings as service
from selling.services import cancellations

router = Router(tags=['I3. Bookings & Cancellations'])


@router.get('', response=NinjaPaginationResponseSchema[BookingOut])
@requires('selling.view')
@paginate()
def list_bookings(request, filters: Query[BookingFilter]):
    """
    Returns bookings, newest first, filtered by sailing, cabin, seller, status or UC Ref.
    """
    return filters.filter(Booking.objects.order_by('-created_at'))


@router.post('', response=BookingOut)
@requires('selling.book')
def create_booking(request, payload: BookingIn,
                   idempotency_key: Optional[str] = Header(default=None, alias='Idempotency-Key')):
    """
    Books a cabin, either from a hold (`mode: from_hold`) or directly (`mode: direct`), at its price now, and stores a
    snapshot of the price and of the tiers of the cancellation policy the client acknowledged. Converting someone
    else's hold needs `selling.release_any` (403). The sailing must be current and not yet departed, the cabin a
    current cabin of its ship, and the policy active (422).

    Responds 409 `HOLD_NOT_ACTIVE` when the hold has ended, `CABIN_ALREADY_BOOKED` when the cabin is booked,
    `HOLD_EXISTS` when a direct booking's cabin is held (book from the hold instead), `CABIN_UNPRICED` when it has no
    price, `FX_STALE` when it was shown with live rates that are out of date, and `FX_RATE_MISSING` when there is no
    rate for `display_currency`. Repeating a request with the same `Idempotency-Key` returns the first booking; using
    the key for another booking responds 409 `IDEMPOTENT_REPLAY`.
    """
    # acknowledge_policy has done its job: the schema only accepts `true`.
    terms = payload.dict(exclude={'acknowledge_policy'})
    return service.create_booking(user=request.auth, idempotency_key=idempotency_key, **terms)


@router.get('/{booking_id}', response=BookingOut)
@requires('selling.view')
def get_booking(request, booking_id: uuid.UUID):
    """
    Returns a booking with its pricing snapshot and, once cancelled, the cancellation.
    """
    return get_object_or_404(Booking, id=booking_id)


@router.get('/{booking_id}/cancel/quote', response=CancellationQuoteOut)
@requires('selling.view')
def quote_booking_cancellation(request, booking_id: uuid.UUID):
    """
    Calculates the charge for cancelling today, without cancelling: the days before departure select one of the tiers
    the client acknowledged (the highest also covers any days beyond it), which charges a share of the total, a share
    of the cost of sale or a fixed amount. A policy with non-refundable services adds the booking's custom costs in
    full. The charge is limited to the total. Responds 409 `BOOKING_CANCELLED` for a cancelled booking and 422 once the
    sailing has departed.
    """
    booking = get_object_or_404(Booking.objects.select_related('sailing'), id=booking_id)
    return cancellations.quote_cancellation(booking)


@router.post('/{booking_id}/cancel', response=BookingOut)
@requires('selling.cancel')
def cancel_booking(request, payload: CancellationIn, booking_id: uuid.UUID):
    """
    Cancels a booking for the charge its policy decides, which the seller confirms by entering it: it must match
    `GET /api/bookings/{booking_id}/cancel/quote` to 2 decimal places, in the booking's currency (422 otherwise). The
    calculation is recorded in the audit log, the cabin can be sold again at once, and Sales are emailed that it is
    available at its current price. Responds 409 `BOOKING_CANCELLED` if already cancelled, and 422 once the sailing
    has departed.
    """
    booking = get_object_or_404(Booking, id=booking_id)
    return cancellations.cancel_booking(booking, user=request.auth, amount=payload.charge.amount,
                                        currency=payload.charge.currency, reason=payload.reason)
