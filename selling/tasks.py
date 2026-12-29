"""Background jobs for holds. Celery beat runs each every minute (CELERY_BEAT_SCHEDULE in settings.py)."""
from celery import shared_task

from selling.services import holds


@shared_task
def expire_overdue_holds() -> int:
    """Record the expiry of holds past their expiry."""
    return holds.expire_overdue_holds()


@shared_task
def send_hold_reminders() -> int:
    """Email the holders whose reminders are due."""
    return holds.send_due_reminders()
