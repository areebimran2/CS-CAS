"""
Bookings (spec I3): a cabin sold on a sailing, from a hold or directly, at the price of the moment.

A booking keeps a snapshot (fields.html I3, "Prices Snapshot"): the pricing engine's price for the booked occupancy
and channel at the moment of booking, and the tiers of the cancellation policy the client acknowledged. Later changes
to the pricing or the policy don't change what was sold.

Booking locks the sailing first, then the hold it converts, the same order as every other write to holds and sailings.
"""
from django.db import transaction
from django.utils import timezone

from catalogs.models import CancellationPolicy
from common.dates import display_moment
from common.enums import CabinAvailability, HoldStatus
from common.exceptions import FXRatesStaleError, IdempotentReplayError, ValidationFailedError
from myauth.services.profile import fx_mode_for
from pricing.services.costs import price_cabin
from pricing.services.snapshots import make_snapshot
from selling.models import Booking, Hold
from selling.services import events, holds


@transaction.atomic
def create_booking(*, mode, **fields) -> Booking:
    """Book a cabin from a hold (`mode='from_hold'`) or directly (`mode='direct'`)."""
    book = _book_from_hold if mode == 'from_hold' else _book_directly
    return book(**fields)


def _book_from_hold(*, user, hold_id, idempotency_key=None, **terms) -> Booking:
    """
    Convert a live hold into a booking with its UC Ref. The holder converts their own holds; converting someone
    else's needs `selling.release_any`. The hold's reminders stop, and its pending release requests are closed.
    """
    if earlier := _booked_before(idempotency_key, user, hold_id=hold_id):
        return earlier
    hold = Hold.objects.filter(id=hold_id).first()
    if hold is None:
        raise ValidationFailedError(errors=[{'field': 'hold_id', 'message': 'No hold with this id'}])

    sailing = holds.lock_sailing(hold.sailing_id)
    hold = holds.lock_live_hold(hold)
    holds.require_holder(hold, user, 'Only the holder, or a user who may release any hold, can book from it.')
    cabin = holds.cabin_on(sailing, hold.cabin_id)

    booking = _save_booking(user=user, sailing=sailing, cabin=cabin, uc_ref=hold.uc_ref, hold=hold,
                            idempotency_key=idempotency_key, **terms)
    holds.end_holds([hold], HoldStatus.CONVERTED, by=user)
    return booking


def _book_directly(*, user, sailing_id, cabin_id, uc_ref, idempotency_key=None, **terms) -> Booking:
    """Book a cabin nobody holds or has booked. A held cabin is booked from its hold instead."""
    if earlier := _booked_before(idempotency_key, user, sailing_id=sailing_id, cabin_id=cabin_id):
        return earlier
    sailing = holds.lock_sailing(sailing_id)
    cabin = holds.cabin_on(sailing, cabin_id)
    holds.require_free(sailing, cabin)
    return _save_booking(user=user, sailing=sailing, cabin=cabin, uc_ref=uc_ref, idempotency_key=idempotency_key,
                         **terms)


def _save_booking(*, user, sailing, cabin, occupancy, channel, cancellation_policy_id, fx_mode=None,
                  display_currency=None, **fields) -> Booking:
    """Price the cabin now, as the pricing views do, save the booking with its snapshot, and announce it."""
    policy = _active_policy(cancellation_policy_id)
    fx_mode = fx_mode_for(user, fx_mode)
    now = timezone.now()
    line = price_cabin(sailing, cabin, moment=now, fx_mode=fx_mode, display_currency=display_currency)
    _require_fresh_rates(line['fx'])

    booking = Booking.objects.create(
        user=user, sailing=sailing, cabin=cabin, occupancy=occupancy, channel=channel, cancellation_policy=policy,
        snapshot={
            'pricing': make_snapshot(line, occupancy, channel, priced_at=now, fx_mode=fx_mode),
            'fx_mode': fx_mode,  # the seller's mode; `pricing.fx` records the conversion when there was one
            'cancellation_policy': _policy_terms(policy),
        },
        **fields)
    events.announce('booking.created', booking, by=user)
    was = CabinAvailability.RESERVED if booking.hold_id else CabinAvailability.AVAILABLE
    events.cabin_changed(booking, was, CabinAvailability.BOOKED, by=user)
    return booking


# -- Rules

def _booked_before(idempotency_key, user, **request):
    """
    The booking an earlier request with this Idempotency-Key made (spec2 6), if it was this same request: by the same
    user, for the same hold or the same sailing and cabin.
    """
    if not idempotency_key:
        return None
    earlier = Booking.objects.filter(idempotency_key=idempotency_key).first()
    if earlier and (earlier.user_id != user.id or any(getattr(earlier, name) != value
                                                       for name, value in request.items())):
        raise IdempotentReplayError(detail='This Idempotency-Key was already used for a different booking.')
    return earlier


def _active_policy(policy_id) -> CancellationPolicy:
    """The cancellation policy shown to the client. Only active policies can be chosen."""
    policy = CancellationPolicy.objects.filter(id=policy_id, is_active=True).first()
    if policy is None:
        raise ValidationFailedError(errors=[{'field': 'cancellation_policy_id',
                                             'message': 'No active cancellation policy with this id'}])
    return policy


def _require_fresh_rates(fx) -> None:
    """Refuse a price shown with a stale live rate (Plain_Spec S: "refresh or switch to Manual")."""
    if fx['is_stale']:
        fetched = display_moment(fx['rates_fetched_at'])
        raise FXRatesStaleError(detail=f'The live exchange rates were fetched on {fetched}. Refresh them, or book in '
                                       f'manual FX mode.')


def _policy_terms(policy) -> dict:
    """The cancellation policy as the client acknowledged it, so later edits to it don't change this booking."""
    tiers = policy.cancellationpolicytier_set.order_by('min_days')
    return {
        'id': str(policy.id),
        'name': policy.name,
        'non_refundable': policy.non_refundable,
        'tiers': [{'min_days': tier.min_days, 'max_days': tier.max_days, 'charge_type': tier.charge_type,
                   'value': format(tier.value, 'f')} for tier in tiers],
    }
