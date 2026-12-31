"""
Background jobs for selling. Celery beat runs the hold sweeps every minute (CELERY_BEAT_SCHEDULE in settings.py);
the notifications are queued when a booking is cancelled or a release request is made or ends.
"""
from celery import shared_task

from cs_cas.celery import EMAIL_TASK
from selling.models import Booking, ReleaseRequest
from selling.services import holds, notifications

RELEASE_REQUESTS = ReleaseRequest.objects.select_related('requested_by', 'hold__user', 'hold__cabin',
                                                         'hold__sailing__ship')


@shared_task
def expire_overdue_holds() -> int:
    """Record the expiry of holds past their expiry."""
    return holds.expire_overdue_holds()


@shared_task
def send_hold_reminders() -> int:
    """Email the holders whose reminders are due."""
    return holds.send_due_reminders()


@shared_task(**EMAIL_TASK)
def notify_cabin_available(booking_id) -> None:
    """Tell Sales that a cancelled booking's cabin is available again."""
    notifications.cabin_available(Booking.objects.select_related('sailing__ship', 'cabin').get(id=booking_id))


@shared_task(**EMAIL_TASK)
def notify_release_requested(release_request_id) -> None:
    """Ask the holder to release their hold."""
    notifications.release_requested(RELEASE_REQUESTS.get(id=release_request_id))


@shared_task(**EMAIL_TASK)
def notify_release_requests_ended(release_request_ids) -> None:
    """Tell each requester their request was approved, denied or closed."""
    for release_request in RELEASE_REQUESTS.filter(id__in=release_request_ids):
        notifications.release_request_ended(release_request)
