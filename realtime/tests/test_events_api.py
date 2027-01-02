"""Polling for real-time events: GET /api/realtime/events (realtime/api/events.py), and the history they come from."""
import time
import uuid

import pytest

from common import realtime
from common.testing import ApiClient


@pytest.fixture
def sent(django_capture_on_commit_callbacks, sailing):
    """Three events sent to the sailing's room: their ids, oldest first."""
    room = f'sailing:{sailing.id}'
    with django_capture_on_commit_callbacks(execute=True):
        for number in range(3):
            realtime.publish('pricing.updated', [room], {'number': number})
    return [event['id'] for event in realtime.events_after(room)]


def poll(user, room, **params):
    return ApiClient(user).get('/api/realtime/events', {'room': room, **params})


def test_polling_returns_the_events_after_the_one_given(listener, sailing, sent):
    response = poll(listener, f'sailing:{sailing.id}', after=sent[0])
    assert response.status_code == 200
    assert [(event['id'], event['data']) for event in response.json()] == [(sent[1], {'number': 1}),
                                                                           (sent[2], {'number': 2})]


def test_polling_without_after_returns_every_event_kept(listener, sailing, sent):
    assert [event['id'] for event in poll(listener, f'sailing:{sailing.id}').json()] == sent


def test_each_event_says_its_type_room_time_and_who_made_the_change(listener, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        realtime.publish('discount.activated', ['company'], {'discount_id': 'd1'}, by=listener)
    [event] = poll(listener, 'company').json()
    assert event == {'type': 'discount.activated', 'room': 'company', 'id': event['id'], 'ts': event['ts'],
                     'by_user': {'id': str(listener.id), 'name': None}, 'data': {'discount_id': 'd1'}}


def test_nothing_is_sent_for_a_change_that_is_rolled_back(listener, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=False):
        realtime.publish('discount.activated', ['company'], {})
    assert poll(listener, 'company').json() == []


def test_events_are_kept_for_ten_minutes(listener, sailing, sent, monkeypatch):
    ten_minutes_later = time.time() + realtime.HISTORY_SECONDS + 1
    monkeypatch.setattr(realtime.time, 'time', lambda: ten_minutes_later)
    response = poll(listener, f'sailing:{sailing.id}', after=sent[0])
    assert (response.status_code, response.json()['type']) == (410, 'EVENTS_EXPIRED')
    assert poll(listener, f'sailing:{sailing.id}').json() == []


def test_at_most_so_many_events_are_kept(listener, sailing, sent, monkeypatch, django_capture_on_commit_callbacks):
    monkeypatch.setattr(realtime, 'MAX_EVENTS', 3)
    with django_capture_on_commit_callbacks(execute=True):
        realtime.publish('pricing.updated', [f'sailing:{sailing.id}'], {'number': 3})
    response = poll(listener, f'sailing:{sailing.id}', after=sent[0])
    assert (response.status_code, response.json()['type']) == (410, 'EVENTS_EXPIRED')
    assert poll(listener, f'sailing:{sailing.id}', after=sent[1]).status_code == 200


@pytest.mark.parametrize('room, status', [
    ('ship:{ship_id}', 403),  # the listener may view sailings, not ships
    ('user:{someone}', 403),
    ('sailing:{someone}', 404),
    ('anything', 404),
])
def test_polling_needs_the_rooms_permission_and_a_room_that_exists(listener, sailing, room, status):
    room = room.format(ship_id=sailing.ship_id, someone=uuid.uuid4())
    assert poll(listener, room).status_code == status


def test_polling_needs_realtime_subscribe(make_user):
    assert poll(make_user(permissions=['sailings.view']), 'company').status_code == 403


def test_a_users_own_room_needs_no_other_permission(listener):
    assert poll(listener, f'user:{listener.id}').status_code == 200


def test_after_must_be_an_event_id(listener):
    assert poll(listener, 'company', after='yesterday').status_code == 422
