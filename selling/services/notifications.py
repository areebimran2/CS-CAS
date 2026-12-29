"""Emails to Sales about cabins (Plain_Spec P). The worker sends them (selling/tasks.py), after the change commits."""
from itertools import product

from django.conf import settings
from django.core.mail import EmailMessage
from django.db.models import Q
from django.utils import timezone

from common.dates import display_date
from common.enums import FXMode, Occupancy, UserStatus
from myauth.models import User
from pricing.services.costs import price_cabin
from pricing.services.engine import CHANNELS, round_display


def email_cabin_available(booking) -> None:
    """
    Tell Sales a cancelled booking's cabin is available again, with its price now (spec.html 7: "email all Sales with
    cabin availability & current pricing"). One email, with the recipients in BCC so they don't see each other.
    """
    recipients = _sales_emails()
    if not recipients:
        return
    sailing, cabin = booking.sailing, booking.cabin
    departure = f'{sailing.ship.name}, departing {display_date(sailing.departure_date)} ({sailing.nights} nights)'
    EmailMessage(
        subject=f'Cabin {cabin.number} is available on {departure}',
        body=(f'Cabin {cabin.number} ({cabin.name}) on {departure} is available again after a cancellation.\n\n'
              f'{_price_now(sailing, cabin)}'),
        from_email=settings.DEFAULT_FROM_EMAIL,
        bcc=recipients,
    ).send()


def _sales_emails() -> list:
    """The active users who sell cabins (`selling.reserve`) and want "cabin available" emails."""
    sellers = Q(is_superuser=True) | Q(roles__permissions__key='selling.reserve')
    users = User.objects.filter(sellers, status=UserStatus.ACTIVE, preferences__notify_cabin_avail=True)
    return sorted(set(users.values_list('email', flat=True)))


def _price_now(sailing, cabin) -> str:
    """The cabin's final sale prices now, in the price's own currency, one line per occupancy and channel."""
    pricing = price_cabin(sailing, cabin, moment=timezone.now(), fx_mode=FXMode.MANUAL)['pricing']
    if pricing is None:
        return 'It has no price on this sailing yet.'
    lines = [f'{occupancy.label}, {channel.label}: {round_display(pricing.sale(occupancy, channel).final)} '
             f'{pricing.currency}' for occupancy, channel in product(Occupancy, CHANNELS)]
    return 'Its price now:\n' + '\n'.join(lines)
