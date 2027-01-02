"""
Background jobs for real-time updates. Celery beat runs the lock expiry sweep every few seconds (CELERY_BEAT_SCHEDULE
in settings.py).
"""
from celery import shared_task

from realtime.services import locks


@shared_task
def announce_lock_expiries() -> int:
    """Announce the collaborative locks that have expired."""
    return locks.announce_expiries()
