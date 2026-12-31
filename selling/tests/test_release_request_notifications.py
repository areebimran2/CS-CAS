"""
Tests for what the holder and the requester are told about a release request (Plain_Spec P, fields.html I5), by
email. Browser push follows the same rules (myauth/tests/test_notifications.py).
"""
from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from selling.models import ReleaseRequest
from selling.services.holds import expire_overdue_holds
from selling.tests.conftest import add_hold, price


@pytest.fixture
def notified(django_capture_on_commit_callbacks):
    """Run `action`, then send the notifications it queued, as if its transaction had committed."""
    def notified(action):
        with django_capture_on_commit_callbacks(execute=True):
            response = action()
        return response
    return notified


@pytest.fixture
def hold(sailing, cabin_402, holder):
    return add_hold(sailing, cabin_402, holder)


@pytest.fixture
def pending(other_client, notified, hold):
    """A release request by `other`, after its email to the holder has gone."""
    notified(lambda: other_client.post(f'/api/holds/{hold.id}/release-request', {'reason': 'Client ready to book'}))
    mail.outbox.clear()
    return ReleaseRequest.objects.get()


def test_the_holder_is_asked_to_release(other_client, other, notified, hold):
    notified(lambda: other_client.post(f'/api/holds/{hold.id}/release-request', {'reason': 'Client ready to book'}))

    email = mail.outbox[0]
    assert email.bcc == ['holder@example.com']
    assert email.subject == f'{other.first_name} {other.last_name} asks you to release cabin 402'
    assert 'Their reason: Client ready to book' in email.body


@pytest.mark.parametrize('decision, said', [('approve', 'was approved. The cabin is free now.'),
                                            ('deny', 'was denied. The holder is keeping the hold.')])
def test_the_requester_hears_the_decision(holder_client, notified, pending, decision, said):
    notified(lambda: holder_client.post(f'/api/release-requests/{pending.id}/{decision}'))

    email = mail.outbox[0]
    assert email.bcc == ['other@example.com']
    assert said in email.body


def test_the_requester_hears_when_the_hold_expires(notified, pending):
    pending.hold.expires_at = timezone.now() - timedelta(minutes=1)
    pending.hold.save()

    notified(expire_overdue_holds)

    assert 'was closed. The hold expired, so the cabin is free now.' in mail.outbox[0].body


def test_the_requester_hears_when_the_cabin_is_booked(holder_client, notified, sailing, cabin_402, policy, pending):
    price(sailing, cabin_402)

    notified(lambda: holder_client.post('/api/bookings', {
        'mode': 'from_hold', 'hold_id': str(pending.hold_id), 'occupancy': '2-pax', 'channel': 'b2c',
        'cancellation_policy_id': str(policy.id), 'acknowledge_policy': True}))

    assert 'was closed. The cabin was booked.' in mail.outbox[0].body


def test_users_who_turned_release_requests_off_are_not_told(holder_client, other, notified, pending):
    other.preferences.notify_release_request = False
    other.preferences.save()

    notified(lambda: holder_client.post(f'/api/release-requests/{pending.id}/deny'))

    assert mail.outbox == []
