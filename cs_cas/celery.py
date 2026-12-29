"""
The Celery app that runs background jobs (spec2 section 1: "Background workers for email, reminders, ..."). Its
settings are the CELERY_* ones in settings.py, and tasks are found in each app's tasks.py. Start a worker with its
scheduler with `make worker`.
"""
import os

from celery import Celery

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'cs_cas.settings')

app = Celery('cs_cas')
app.config_from_object('django.conf:settings', namespace='CELERY')
app.autodiscover_tasks()
