"""
Background jobs for discounts. Celery beat runs the status sweep every minute (CELERY_BEAT_SCHEDULE in settings.py);
announcements are queued when a discount starts or stops.
"""
from celery import shared_task

from cs_cas.celery import EMAIL_TASK
from discounts.models import Discount
from discounts.services import announcements
from discounts.services import discounts as service


@shared_task
def update_discount_statuses() -> int:
    """Record the discounts whose window has started or ended, and announce them. Warn of those ending soon."""
    service.warn_expiring()
    return service.update_statuses()


@shared_task(**EMAIL_TASK)
def announce_discount(discount_id, event) -> None:
    """Tell Sales that a discount has started or ended."""
    announcements.announce(Discount.objects.get(id=discount_id), event)
