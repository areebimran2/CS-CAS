"""
Tests for telling users about events (Plain_Spec P): one email to those who want the event, and a browser push to
each browser of those who turned push on.
"""
import uuid

import pytest
from django.core import mail

from common.enums import NotificationEvent, UserStatus
from myauth.models import PushSubscription
from myauth.services.notifications import notify

CABIN_AVAILABLE = NotificationEvent.CABIN_AVAILABLE


def send(users, event=CABIN_AVAILABLE):
    notify(event, users, subject='Cabin 402 is available', body='Cabin 402 is available again.',
           summary='Ship A, departing 01 October 2025', data={'cabin_id': uuid.UUID(int=402)}, ttl=3600)


def browser(user, name):
    return PushSubscription.objects.create(user=user, endpoint=f'https://push.example.com/{name}', p256dh='key',
                                           auth='secret')


@pytest.fixture
def pushing(make_user):
    """A user who may receive push and turned it on, with two browsers."""
    user = make_user(permissions=['push.subscribe'], email='pushing@example.com')
    user.preferences.opt_in_enabled = True
    user.preferences.save()
    browser(user, 'laptop')
    browser(user, 'phone')
    return user


# -- Email

def test_one_email_to_the_users_who_want_the_event(make_user):
    wants = make_user(email='wants@example.com')
    opted_out = make_user(email='opted-out@example.com')
    opted_out.preferences.notify_cabin_avail = False
    opted_out.preferences.save()
    suspended = make_user(email='suspended@example.com', status=UserStatus.SUSPENDED)

    send([wants, opted_out, suspended])

    assert len(mail.outbox) == 1
    email = mail.outbox[0]
    assert (email.to, email.bcc, email.subject) == ([], ['wants@example.com'], 'Cabin 402 is available')


def test_each_event_has_its_own_preference(make_user):
    user = make_user()
    user.preferences.notify_cabin_avail = False
    user.preferences.save()

    send([user], NotificationEvent.FLASH_SALE)

    assert len(mail.outbox) == 1


# -- Browser push

def test_a_push_to_each_browser_of_users_who_turned_it_on(web_push, pushing, make_user):
    not_opted_in = make_user(permissions=['push.subscribe'])
    browser(not_opted_in, 'other')

    send([pushing, not_opted_in])

    assert sorted(push['endpoint'] for push in web_push) == ['https://push.example.com/laptop',
                                                             'https://push.example.com/phone']
    assert web_push[0]['message'] == {'event': 'cabin_available', 'title': 'Cabin 402 is available',
                                      'body': 'Ship A, departing 01 October 2025',
                                      'data': {'cabin_id': str(uuid.UUID(int=402))}}
    assert web_push[0]['ttl'] == 3600


def test_push_needs_the_permission(web_push, pushing):
    pushing.roles.all().delete()

    send([pushing])

    assert web_push == []
    assert len(mail.outbox) == 1  # email doesn't need it


def test_a_browser_the_push_service_says_is_gone_is_forgotten(web_push, pushing):
    web_push.answer = 410

    send([pushing])

    assert not PushSubscription.objects.exists()
    assert len(mail.outbox) == 1


def test_other_push_failures_are_skipped(web_push, pushing):
    web_push.answer = 500

    send([pushing])

    assert PushSubscription.objects.count() == 2
    assert len(mail.outbox) == 1


def test_no_push_without_vapid_keys(monkeypatch, pushing):
    monkeypatch.setattr('myauth.services.push.webpush', lambda **kwargs: pytest.fail('pushed without keys'))

    send([pushing])

    assert len(mail.outbox) == 1
