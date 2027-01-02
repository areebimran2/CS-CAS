"""
Holds (spec I2): a cabin reserved on a sailing for a UC Ref, until the hold's expiry.

A cabin is held while it has a live hold: one that is active and not yet past its expiry (`Hold.objects.live()`).
So a cabin is free the moment its hold expires; the minute-by-minute sweep (`expire_overdue_holds`) only records it.

Creating a hold locks the sailing, so two people trying to hold the same cabin are served one after the other (and
`uidx_holds_active` refuses a second active hold if anything slips past). Extending or releasing locks the hold.
Bookings use the same checks of whether a cabin can be sold (lock_sailing, cabin_on, require_free), and end the hold
they convert with end_holds.

Making and ending a hold is announced in real time, with the change to its cabin's status (selling/services/events.py).
Extending one isn't: the cabin stays reserved.
"""
from datetime import timedelta
from functools import partial

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from catalogs.services.reserve_settings import get_reserve_settings
from common.dates import display_date, display_moment
from common.enums import BookingStatus, CabinAvailability, HoldStatus, ReleaseRequestStatus
from common.exceptions import (
    ActiveHoldExistsError,
    CabinAlreadyBookedError,
    HoldExtensionLimitError,
    HoldNotActiveError,
    IdempotentReplayError,
    PermissionDeniedError,
    ValidationFailedError,
)
from seasons_sailings.models import Sailing
from selling import tasks
from selling.models import Booking, Hold, ReleaseRequest
from selling.services import events
from ships_cabins.models import Cabin


@transaction.atomic
def create_hold(*, user, sailing_id, cabin_id, uc_ref, notes=None, expires_at=None, idempotency_key=None) -> Hold:
    """
    Reserve a cabin on a sailing until the reserve settings' hold time has passed, or until `expires_at` for a user
    allowed to override it. A retry with the same Idempotency-Key returns the hold the first request made.
    """
    if idempotency_key and (earlier := _hold_made_with(idempotency_key, user, sailing_id, cabin_id)):
        return earlier

    now = timezone.now()
    policy = get_reserve_settings()
    sailing = lock_sailing(sailing_id)
    cabin = cabin_on(sailing, cabin_id)
    require_free(sailing, cabin)

    hold = Hold(user=user, sailing=sailing, cabin=cabin, uc_ref=uc_ref, notes=notes, idempotency_key=idempotency_key,
                expires_at=_expiry(user, expires_at, policy, now))
    hold.next_reminder_at = _first_reminder(hold.expires_at, policy.reminder_schedule_minutes, now)
    hold.save()
    events.announce('hold.created', hold, by=user)
    events.cabin_changed(hold, CabinAvailability.AVAILABLE, CabinAvailability.RESERVED, by=user)
    return hold


@transaction.atomic
def extend_hold(hold: Hold, *, user) -> Hold:
    """Add the reserve settings' extension time to the hold's expiry, as often as they allow. Holders only."""
    hold = lock_live_hold(hold)
    if hold.user_id != user.id:
        raise PermissionDeniedError(detail='Only the holder can extend a hold.')
    policy = get_reserve_settings()
    if not policy.allow_extensions or hold.extension_count >= policy.max_extensions:
        raise HoldExtensionLimitError(detail=f'The reserve settings allow {_extensions(policy)} per hold.')

    hold.expires_at += timedelta(minutes=policy.extension_minutes)
    hold.extension_count += 1
    hold.next_reminder_at = _first_reminder(hold.expires_at, policy.reminder_schedule_minutes, timezone.now())
    hold.save()
    return hold


@transaction.atomic
def release_hold(hold: Hold, *, user) -> Hold:
    """Free the cabin before the hold expires. Holders release their own holds; others need `selling.release_any`."""
    hold = lock_live_hold(hold)
    require_holder(hold, user, 'Only the holder, or a user who may release any hold, can release it.')
    end_holds([hold], HoldStatus.RELEASED, by=user)
    hold.refresh_from_db()
    return hold


# -- Whether a cabin can be sold on a sailing: shared with bookings

def lock_sailing(sailing_id) -> Sailing:
    """
    The sailing to sell a cabin on: current, and not yet departed. It stays locked until the transaction ends, so
    holds and bookings on it are made one at a time (replace_sailing locks it too).
    """
    sailing = Sailing.objects.select_for_update().filter(id=sailing_id).first()
    if sailing is None or sailing.is_archived:
        message = 'No sailing with this id' if sailing is None else 'The sailing is archived'
        raise ValidationFailedError(errors=[{'field': 'sailing_id', 'message': message}])
    if sailing.departure_date < timezone.localdate():
        raise ValidationFailedError(errors=[{'field': 'sailing_id', 'message': (
            f'The sailing departed on {display_date(sailing.departure_date)}')}])
    return sailing


def cabin_on(sailing, cabin_id) -> Cabin:
    """The cabin to sell: a current cabin of the sailing's ship."""
    cabin = Cabin.objects.filter(id=cabin_id, ship_id=sailing.ship_id).first()
    if cabin is None or cabin.is_archived:
        message = 'No cabin of the sailing\'s ship with this id' if cabin is None else 'The cabin is archived'
        raise ValidationFailedError(errors=[{'field': 'cabin_id', 'message': message}])
    return cabin


def require_free(sailing, cabin) -> None:
    """
    Ensure nobody has booked or holds the cabin on the sailing, the holder included: a holder extends the hold or
    books from it instead. A hold found past its expiry is recorded as expired, so the cabin can be sold again.
    """
    if Booking.objects.filter(sailing=sailing, cabin=cabin, status=BookingStatus.ACTIVE).exists():
        raise CabinAlreadyBookedError(detail=f'Cabin {cabin.number} is already booked on this sailing.')
    held = Hold.objects.live().filter(sailing=sailing, cabin=cabin).first()
    if held:
        raise ActiveHoldExistsError(
            detail=f'Cabin {cabin.number} is held until {display_moment(held.expires_at)}. You may request a release.',
            errors=[{'field': 'cabin_id', 'message': f'Held by hold {held.id}'}])
    end_holds(Hold.objects.filter(sailing=sailing, cabin=cabin, status=HoldStatus.ACTIVE), HoldStatus.EXPIRED)


# -- Ending holds: shared with release requests, and bookings (which convert holds)

def end_holds(holds, status, *, by=None) -> None:
    """
    Record that these holds have ended (released, expired or converted), announce it, and close the release requests
    still waiting on them, telling their requesters: there is no hold left to release. `by` is who ended them (None
    for an expiry).
    """
    ids = [hold.id for hold in holds]
    Hold.objects.filter(id__in=ids).update(status=status, next_reminder_at=None)
    for hold in Hold.objects.filter(id__in=ids).select_related('sailing'):
        events.announce(f'hold.{status}', hold, by=by)
        if status != HoldStatus.CONVERTED:  # the booking made from a hold announces its cabin as booked
            events.cabin_changed(hold, CabinAvailability.RESERVED, CabinAvailability.AVAILABLE, by=by)
    waiting = ReleaseRequest.objects.filter(hold_id__in=ids, status=ReleaseRequestStatus.PENDING)
    closed = list(waiting.values_list('id', flat=True))
    waiting.update(status=ReleaseRequestStatus.CLOSED, decided_at=timezone.now())
    tell_requesters(closed)


def tell_requesters(release_request_ids) -> None:
    """Once the change commits, tell each requester how their release request ended (selling/tasks.py)."""
    if release_request_ids:
        ids = [str(release_request_id) for release_request_id in release_request_ids]
        transaction.on_commit(lambda: tasks.notify_release_requests_ended.delay(ids))


def require_holder(hold: Hold, user, message: str) -> None:
    """Ensure the user is the holder, or may act on anyone's holds (`selling.release_any`)."""
    if hold.user_id != user.id and not user.has_perm('selling.release_any'):
        raise PermissionDeniedError(detail=message)


def lock_live_hold(hold: Hold) -> Hold:
    """The hold, locked until the transaction ends. It must still hold its cabin (409 HOLD_NOT_ACTIVE)."""
    hold = Hold.objects.select_for_update().get(pk=hold.pk)
    if hold.current_status != HoldStatus.ACTIVE:
        raise HoldNotActiveError(detail=f'The hold is {hold.current_status}.')
    return hold


# -- The minute-by-minute sweeps (selling/tasks.py)

@transaction.atomic
def expire_overdue_holds() -> int:
    """Record the expiry of the active holds past their expiry. Returns how many there were."""
    overdue = list(Hold.objects.filter(status=HoldStatus.ACTIVE, expires_at__lte=timezone.now())
                   .select_for_update(skip_locked=True))  # holds being extended or released right now wait a minute
    end_holds(overdue, HoldStatus.EXPIRED)
    return len(overdue)


@transaction.atomic
def send_due_reminders() -> int:
    """
    Email each holder whose reminder is due (Plain_Spec J: "e.g., 2 days & 1 day before expiry"), once, and move the
    hold on to its next reminder. Reminders missed while the worker was down make one email, not several.
    """
    now = timezone.now()
    schedule = get_reserve_settings().reminder_schedule_minutes
    due = list(Hold.objects.live().filter(next_reminder_at__lte=now)
               .select_related('user', 'cabin', 'sailing__ship')
               .select_for_update(skip_locked=True, of=('self',)))
    for hold in due:
        transaction.on_commit(partial(_email_reminder, hold))
        hold.next_reminder_at = _next_reminder(hold.expires_at, schedule, now)
    Hold.objects.bulk_update(due, ['next_reminder_at'])
    return len(due)


# -- Rules

def _hold_made_with(idempotency_key, user, sailing_id, cabin_id):
    """The hold an earlier request with this Idempotency-Key made (spec2 6), if it was this same request."""
    earlier = Hold.objects.filter(idempotency_key=idempotency_key).first()
    if earlier and (earlier.user_id, earlier.sailing_id, earlier.cabin_id) != (user.id, sailing_id, cabin_id):
        raise IdempotentReplayError(detail='This Idempotency-Key was already used for a different hold.')
    return earlier


def _expiry(user, requested, policy, now):
    """The policy's expiry, or the one requested by a user allowed to override it (fields.html I2)."""
    if requested is None:
        return now + timedelta(minutes=policy.max_hold_minutes)
    if not user.has_perm('selling.override_hold_expiry'):
        raise PermissionDeniedError(detail='Setting the expiry requires the permission: selling.override_hold_expiry')
    if requested <= now:
        raise ValidationFailedError(errors=[{'field': 'expires_at', 'message': 'Must be in the future'}])
    return requested


# -- Reminders

def _reminder_times(expires_at, schedule) -> list:
    """When each reminder falls due: the given numbers of minutes before the expiry, earliest first."""
    return sorted(expires_at - timedelta(minutes=minutes) for minutes in schedule)


def _first_reminder(expires_at, schedule, now):
    """
    The first reminder of a new or extended hold. One due at this very moment counts: a 48-hour hold with reminders
    2 days and 1 day before expiry gets both (Plain_Spec T2), the first as soon as it is made.
    """
    return next((at for at in _reminder_times(expires_at, schedule) if at >= now), None)


def _next_reminder(expires_at, schedule, now):
    """The reminder after the one just sent."""
    return next((at for at in _reminder_times(expires_at, schedule) if at > now), None)


def _email_reminder(hold) -> None:
    sailing = hold.sailing
    send_mail(
        subject=f'Your hold on cabin {hold.cabin.number} expires on {display_moment(hold.expires_at)}',
        message=(f'Your hold on cabin {hold.cabin.number} on {sailing.ship.name}, departing '
                 f'{display_date(sailing.departure_date)} ({sailing.nights} nights), for {hold.uc_ref}, expires on '
                 f'{display_moment(hold.expires_at)}.\n\nBook it, extend it or release it before then.'),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[hold.user.email],
    )


def _extensions(policy) -> str:
    if not policy.allow_extensions or policy.max_extensions == 0:
        return 'no extensions'
    return f'{policy.max_extensions} extension{"s" if policy.max_extensions > 1 else ""}'
