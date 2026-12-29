"""
Background jobs for selling. Celery beat runs the hold sweeps every minute (CELERY_BEAT_SCHEDULE in settings.py);
the cabin-available email is queued when a booking is cancelled.
"""
from celery import shared_task

from selling.models import Booking
from selling.services import holds, notifications


@shared_task
def expire_overdue_holds() -> int:
    """Record the expiry of holds past their expiry."""
    return holds.expire_overdue_holds()


@shared_task
def send_hold_reminders() -> int:
    """Email the holders whose reminders are due."""
    return holds.send_due_reminders()


@shared_task
def notify_cabin_available(booking_id) -> None:
    """Email Sales that a cancelled booking's cabin is available again."""
    booking = Booking.objects.select_related('sailing__ship', 'cabin').get(id=booking_id)
    notifications.email_cabin_available(booking)
