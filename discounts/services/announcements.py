"""
Announcing flash sales to Sales (Plain_Spec P: "Discount start/stop announcements to Sales"; spec.html 7: "Email
Sales on activate/deactivate; opt-out respected"). The worker sends them (discounts/tasks.py).
"""
from django.conf import settings
from django.core.mail import EmailMessage

from common.dates import display_date, display_moment
from common.enums import DiscountKind, SalesChannel
from myauth.services.recipients import sales_emails
from pricing.services.engine import round_display

STARTED, ENDED = 'started', 'ended'


def announce(discount, event) -> None:
    """One email, with the recipients in BCC so they don't see each other."""
    recipients = sales_emails(wants='notify_flash_sale')
    if not recipients:
        return
    when = f'{display_moment(discount.starts_at)} to {display_moment(discount.ends_at)}'
    if event == STARTED:
        subject = f'Flash sale: {discount.name}, {_off(discount)} {_channel(discount)} prices'
        body = f'{discount.name} has started: {_off(discount)} {_channel(discount)} prices, from {when}.'
    else:
        subject = f'Flash sale ended: {discount.name}'
        body = f'{discount.name} has ended. It ran from {when}.'
    EmailMessage(subject=subject, body=f'{body}\n\nIt applies to:\n{_scope_in_words(discount)}',
                 from_email=settings.DEFAULT_FROM_EMAIL, bcc=recipients).send()


def _off(discount) -> str:
    """"20% off" or "EUR 100.00 off"."""
    if discount.kind == DiscountKind.PERCENT:
        return f'{(discount.value * 100).normalize():f}% off'
    return f'{discount.currency} {round_display(discount.value)} off'


def _channel(discount) -> str:
    return 'B2B and B2C' if discount.channel == SalesChannel.BOTH else SalesChannel(discount.channel).label


def _scope_in_words(discount) -> str:
    """One line per kind of target, e.g. "- Cabin categories: Premium". A cabin must match every line."""
    targets = (discount.discounttarget_set
               .select_related('sailing__ship', 'category', 'cabin__ship').order_by('target_kind'))
    names = {'Sailings': [], 'Cabin categories': [], 'Cabins': []}
    for target in targets:
        if target.sailing:
            sailing = target.sailing
            names['Sailings'].append(f'{sailing.ship.name}, departing {display_date(sailing.departure_date)}')
        elif target.category:
            names['Cabin categories'].append(target.category.name)
        else:
            names['Cabins'].append(f'{target.cabin.number} on {target.cabin.ship.name}')
    return '\n'.join(f'- {label}: {"; ".join(items)}' for label, items in names.items() if items)
