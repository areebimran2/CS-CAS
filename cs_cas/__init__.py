# Load the Celery app whenever Django starts, so tasks are registered and can be sent.
from cs_cas.celery import app as celery_app

__all__ = ['celery_app']
