"""
What Sales and holders are told about cabins (Plain_Spec P), by email and browser push through
myauth.services.notifications. The worker sends each one (selling/tasks.py), after the change commits.
"""
from datetime import timedelta
from itertools import product

from django.utils import timezone

from common.dates import display_date, display_moment, seconds_until
from common.enums import FXMode, HoldStatus, NotificationEvent, Occupancy, ReleaseRequestStatus
from myauth.services.notifications import notify, sellers
from pricing.services.costs import price_cabin
from pricing.services.engine import CHANNELS, round_display

DAY = int(timedelta(days=1).total_seconds())

# How a release request ended, and what that means for the requester: by its decision, or else by how the hold ended.
DECIDED = {
    ReleaseRequestStatus.APPROVED: ('was approved', 'The cabin is free now.'),
    ReleaseRequestStatus.DENIED: ('was denied', 'The holder is keeping the hold.'),
}
CLOSED_BECAUSE = {
    HoldStatus.RELEASED: ('was closed', 'The hold was released, so the cabin is free now.'),
    HoldStatus.EXPIRED: ('was closed', 'The hold expired, so the cabin is free now.'),
    HoldStatus.CONVERTED: ('was closed', 'The cabin was booked.'),
}


def cabin_available(booking) -> None:
    """
    Tell Sales a cancelled booking's cabin is available again, with its price now (spec.html 7: "email all Sales with
    cabin availability & current pricing").
    """
    sailing, cabin = booking.sailing, booking.cabin
    where = _sailing_in_words(sailing)
    notify(NotificationEvent.CABIN_AVAILABLE, sellers(),
           subject=f'Cabin {cabin.number} is available on {where}',
           body=(f'Cabin {cabin.number} ({cabin.name}) on {where} is available again after a cancellation.\n\n'
                 f'{_price_now(sailing, cabin)}'),
           summary=where, data={'sailing_id': sailing.id, 'cabin_id': cabin.id}, ttl=DAY)


def release_requested(release_request) -> None:
    """Ask the holder to release their hold (fields.html I5: "Requests current holder to release")."""
    hold = release_request.hold
    who = _name(release_request.requested_by)
    reason = f'Their reason: {release_request.reason}\n\n' if release_request.reason else ''
    notify(NotificationEvent.RELEASE_REQUEST, [hold.user],
           subject=f'{who} asks you to release cabin {hold.cabin.number}',
           body=(f'{who} asks you to release your hold on cabin {hold.cabin.number} on '
                 f'{_sailing_in_words(hold.sailing)}, for {hold.uc_ref}.\n\n{reason}'
                 f'Approve or deny the request before your hold expires on {display_moment(hold.expires_at)}.'),
           summary=f'Cabin {hold.cabin.number} on {_sailing_in_words(hold.sailing)}',
           data=_ids(release_request), ttl=seconds_until(hold.expires_at))


def release_request_ended(release_request) -> None:
    """Tell the requester their request was approved, denied, or closed because the hold ended another way."""
    hold = release_request.hold
    ended, meaning = DECIDED.get(release_request.status) or CLOSED_BECAUSE[hold.status]
    notify(NotificationEvent.RELEASE_REQUEST, [release_request.requested_by],
           subject=f'Your release request for cabin {hold.cabin.number} {ended}',
           body=(f'Your request to release cabin {hold.cabin.number} on {_sailing_in_words(hold.sailing)} {ended}. '
                 f'{meaning}'),
           summary=meaning, data=_ids(release_request), ttl=DAY)


# -- Helpers

def _sailing_in_words(sailing) -> str:
    return f'{sailing.ship.name}, departing {display_date(sailing.departure_date)} ({sailing.nights} nights)'


def _price_now(sailing, cabin) -> str:
    """The cabin's final sale prices now, in the price's own currency, one line per occupancy and channel."""
    pricing = price_cabin(sailing, cabin, moment=timezone.now(), fx_mode=FXMode.MANUAL)['pricing']
    if pricing is None:
        return 'It has no price on this sailing yet.'
    lines = [f'{occupancy.label}, {channel.label}: {round_display(pricing.sale(occupancy, channel).final)} '
             f'{pricing.currency}' for occupancy, channel in product(Occupancy, CHANNELS)]
    return 'Its price now:\n' + '\n'.join(lines)


def _name(user) -> str:
    return f'{user.first_name} {user.last_name}'


def _ids(release_request) -> dict:
    hold = release_request.hold
    return {'release_request_id': release_request.id, 'hold_id': hold.id, 'sailing_id': hold.sailing_id,
            'cabin_id': hold.cabin_id}
