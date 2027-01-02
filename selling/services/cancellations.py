"""
Cancellation (spec I4): ending a booking for the charge its cancellation policy decides.

The charge comes from the booking's snapshot: the policy's tiers as the client acknowledged them, and the price the
cabin was sold at (spec2 7). The seller confirms the charge by entering it (fields.html I4). The calculation goes in
the audit log, Sales are emailed that the cabin is available again, and the change is announced in real time.
"""
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from catalogs.services.cancellation_policies import cancellation_charge
from common.dates import display_date
from common.enums import BookingStatus, CabinAvailability
from common.exceptions import BookingCancelledError, ValidationFailedError
from pricing.services.engine import round_display
from reports.services import audit
from seasons_sailings.models import Sailing
from selling import tasks
from selling.models import Booking
from selling.services import events


def quote_cancellation(booking: Booking) -> dict:
    """What cancelling the booking today would charge, and how the charge is made up."""
    _require_active(booking)
    pricing, policy = booking.snapshot['pricing'], booking.snapshot['cancellation_policy']
    total, cos = Decimal(pricing['final']), Decimal(pricing['cos'])
    services = sum((Decimal(custom['amount']) for custom in pricing['custom_costs']), Decimal(0))
    days_out = _days_out(booking.sailing)

    charged = cancellation_charge(policy['tiers'], non_refundable=policy['non_refundable'], days_out=days_out,
                                  total=total, cos=cos, services=services)

    def money(amount):
        return {'amount': amount, 'currency': pricing['currency']}

    return {
        'booking_id': booking.id,
        'policy_name': policy['name'],
        'days_out': days_out,
        'tier': charged['tier'],
        'total': money(total),
        'cos': money(cos),
        'non_refundable_services': money(charged['non_refundable_services']),
        'tier_charge': money(charged['tier_charge']),
        'charge': money(charged['charge']),
        'clamped': charged['clamped'],
    }


@transaction.atomic
def cancel_booking(booking: Booking, *, user, amount: Decimal, currency: str, reason=None) -> Booking:
    """
    Cancel an active booking for the charge its policy decides, which the seller confirms by entering it. The cabin
    can be sold again at once.
    """
    # Locked sailing first, then booking: the order holds and bookings use, so a new booking of the cabin waits.
    Sailing.objects.select_for_update().get(pk=booking.sailing_id)
    booking = Booking.objects.select_for_update().select_related('sailing').get(pk=booking.pk)
    quote = quote_cancellation(booking)
    _require_confirmed(amount, currency, quote['charge'])

    booking.status = BookingStatus.CANCELLED
    booking.cancelled_at = timezone.now()
    booking.cancelled_by = user
    booking.cancellation_charge = quote['charge']['amount']
    booking.cancellation_currency = quote['charge']['currency']
    booking.cancellation_reason = reason
    booking.save()

    # spec.html 7: "audit the calculation"; spec2 7: "store input snapshot + computed charge + chosen tier"
    audit.record(actor=user, entity='booking', entity_id=booking.id, action='cancel',
                 before={'status': BookingStatus.ACTIVE},
                 after={'status': BookingStatus.CANCELLED, 'quote': quote, 'reason': reason,
                        'entered': {'amount': amount, 'currency': currency}})
    transaction.on_commit(lambda: tasks.notify_cabin_available.delay(str(booking.id)))
    events.announce('booking.cancelled', booking, by=user)
    events.cabin_changed(booking, CabinAvailability.BOOKED, CabinAvailability.AVAILABLE, by=user)
    return booking


# -- Rules

def _require_active(booking) -> None:
    if booking.status != BookingStatus.ACTIVE:
        raise BookingCancelledError(detail=f'The booking was cancelled on {display_date(booking.cancelled_at)}.')


def _days_out(sailing) -> int:
    """Whole days from today to departure (spec2 7). A sailing that has departed can't be cancelled."""
    days_out = (sailing.departure_date - timezone.localdate()).days
    if days_out < 0:
        message = f'The sailing departed on {display_date(sailing.departure_date)}'
        raise ValidationFailedError(detail=f'{message}; the booking can\'t be cancelled.',
                                    errors=[{'field': 'booking_id', 'message': message}])
    return days_out


def _require_confirmed(amount, currency, charge) -> None:
    """Ensure the seller entered the policy's charge, as shown: in the booking's currency, to 2 decimal places."""
    expected = f'{round_display(charge["amount"])} {charge["currency"]}'
    if currency != charge['currency']:
        raise ValidationFailedError(errors=[{'field': 'charge.currency',
                                             'message': f'The booking is in {charge["currency"]}'}])
    if round_display(amount) != round_display(charge['amount']):
        raise ValidationFailedError(
            detail=f'The cancellation policy charges {expected} today.',
            errors=[{'field': 'charge.amount', 'message': f'The policy\'s charge is {expected}'}])
