"""
Tests for the minute-by-minute hold sweeps (selling/tasks.py): recording expiries, and sending reminder emails
(Plain_Spec J: "reminder emails (e.g., 2 days & 1 day before expiry)").
"""
from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from common.enums import HoldStatus
from common.testing import published
from selling import tasks
from selling.models import Hold
from selling.tests.conftest import add_hold, hold_body


@pytest.fixture
def run_reminders(django_capture_on_commit_callbacks):
    """Run the reminder sweep, sending its emails as if its transaction had committed."""
    def run():
        with django_capture_on_commit_callbacks(execute=True):
            return tasks.send_hold_reminders()
    return run


# -- Expiry

def test_overdue_holds_are_recorded_as_expired(holder, sailing, cabin_401, cabin_402):
    overdue = add_hold(sailing, cabin_401, holder, expires_in=-timedelta(seconds=1))
    live = add_hold(sailing, cabin_402, holder)

    assert tasks.expire_overdue_holds() == 1

    assert Hold.objects.get(id=overdue.id).status == HoldStatus.EXPIRED
    assert Hold.objects.get(id=live.id).status == HoldStatus.ACTIVE


def test_an_expiry_is_announced_in_real_time(holder, sailing, cabin_401, django_capture_on_commit_callbacks):
    overdue = add_hold(sailing, cabin_401, holder, expires_in=-timedelta(seconds=1))
    with django_capture_on_commit_callbacks(execute=True):
        tasks.expire_overdue_holds()
    cabin = {'sailing_id': str(sailing.id), 'cabin_id': str(cabin_401.id), 'uc_ref': 'UC1'}
    assert published(f'sailing:{sailing.id}') == [
        ('hold.expired', {'hold_id': str(overdue.id), **cabin}),
        ('cabin.status.changed', {**cabin, 'prev': 'reserved', 'new': 'available'}),
    ]


# -- Reminders

def test_a_48_hour_hold_gets_both_reminders(holder_client, sailing, cabin_402):
    """Plain_Spec T2: hold 48 hours, reminders at 2 days and 1 day. The first is due as soon as the hold is made."""
    holder_client.post('/api/holds', hold_body(sailing, cabin_402))
    hold = Hold.objects.get()

    assert hold.next_reminder_at <= timezone.now()
    assert hold.expires_at - hold.next_reminder_at == timedelta(days=2)


def test_a_due_reminder_is_emailed_once_and_the_next_one_set(run_reminders, holder, sailing, cabin_402):
    hold = add_hold(sailing, cabin_402, holder, next_reminder_at=timezone.now())

    assert run_reminders() == 1
    assert run_reminders() == 0

    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == ['holder@example.com']
    assert 'Your hold on cabin 402 expires on' in mail.outbox[0].subject
    assert 'UC1' in mail.outbox[0].body
    hold.refresh_from_db()
    assert hold.next_reminder_at == hold.expires_at - timedelta(days=1)


def test_reminders_missed_while_the_worker_was_down_make_one_email(run_reminders, holder, sailing,
                                                                   cabin_402):
    """Both reminders fell due while nothing ran: the holder gets one email, and the hold has none left."""
    hold = add_hold(sailing, cabin_402, holder, expires_in=timedelta(hours=12),
                    next_reminder_at=timezone.now() - timedelta(hours=36))

    run_reminders()

    assert len(mail.outbox) == 1
    hold.refresh_from_db()
    assert hold.next_reminder_at is None


def test_a_hold_past_its_expiry_gets_no_reminder(run_reminders, holder, sailing, cabin_402):
    add_hold(sailing, cabin_402, holder, expires_in=-timedelta(minutes=1),
             next_reminder_at=timezone.now() - timedelta(days=1))

    assert run_reminders() == 0
    assert mail.outbox == []


def test_extending_moves_the_reminders_with_the_expiry(holder_client, holder, sailing, cabin_402):
    hold = add_hold(sailing, cabin_402, holder, expires_in=timedelta(hours=20))  # both reminders have passed

    holder_client.post(f'/api/holds/{hold.id}/extend')

    hold.refresh_from_db()
    assert hold.next_reminder_at == hold.expires_at - timedelta(days=1)
