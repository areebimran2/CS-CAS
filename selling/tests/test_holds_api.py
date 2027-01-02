"""Tests for holds (spec I2): reserving, extending and releasing a cabin on a sailing."""
from datetime import timedelta

import pytest
from django.utils import timezone

from catalogs.models import ReserveSetting
from common import realtime
from common.enums import HoldStatus, ReleaseRequestStatus
from common.testing import ApiClient, published
from seasons_sailings.models import Sailing
from selling.models import Hold, ReleaseRequest
from selling.tests.conftest import SALES, add_booking, add_hold, hold_body
from ships_cabins.models import Cabin, Ship

HOLDS_URL = '/api/holds'


# -- Reserving

def test_hold_lasts_as_the_reserve_settings_say(holder_client, holder, sailing, cabin_402):
    """Plain_Spec T2: reserve cabin 402; hold 48 hours."""
    before = timezone.now()

    response = holder_client.post(HOLDS_URL, hold_body(sailing, cabin_402, notes='Window cabin'))

    assert response.status_code == 200
    body = response.json()
    assert (body['status'], body['user_id'], body['notes'], body['extension_count']) == (
        'active', str(holder.id), 'Window cabin', 0)
    hold = Hold.objects.get()
    assert before + timedelta(hours=48) <= hold.expires_at <= timezone.now() + timedelta(hours=48)


def test_setting_the_expiry_needs_permission(holder_client, make_user, sailing, cabin_402):
    expires_at = (timezone.now() + timedelta(days=5)).isoformat()
    allowed = ApiClient(make_user(permissions=[*SALES, 'selling.override_hold_expiry']))

    refused = holder_client.post(HOLDS_URL, hold_body(sailing, cabin_402, expires_at=expires_at))
    past = allowed.post(HOLDS_URL, hold_body(sailing, cabin_402, expires_at=timezone.now().isoformat()))
    accepted = allowed.post(HOLDS_URL, hold_body(sailing, cabin_402, expires_at=expires_at))

    assert refused.status_code == 403
    assert past.json()['errors'] == [{'field': 'expires_at', 'message': 'Must be in the future'}]
    assert accepted.status_code == 200
    assert Hold.objects.get().expires_at.isoformat() == expires_at


@pytest.mark.parametrize('by', ['holder', 'other'])
def test_a_held_cabin_cannot_be_held_again(holder_client, other_client, holder, sailing, cabin_402, by):
    """The holder too: a holder extends instead."""
    hold = add_hold(sailing, cabin_402, holder)
    client = {'holder': holder_client, 'other': other_client}[by]

    response = client.post(HOLDS_URL, hold_body(sailing, cabin_402))

    assert response.status_code == 409
    assert response.json()['type'] == 'HOLD_EXISTS'
    assert response.json()['errors'] == [{'field': 'cabin_id', 'message': f'Held by hold {hold.id}'}]


def test_a_booked_cabin_cannot_be_held(holder_client, other, sailing, cabin_402):
    add_booking(sailing, cabin_402, other)

    response = holder_client.post(HOLDS_URL, hold_body(sailing, cabin_402))

    assert response.status_code == 409
    assert response.json()['type'] == 'CABIN_ALREADY_BOOKED'


def test_a_hold_past_its_expiry_no_longer_holds_its_cabin(other_client, holder, sailing, cabin_402):
    """The sweep hasn't run yet, but the cabin is free and the old hold is recorded as expired."""
    overdue = add_hold(sailing, cabin_402, holder, expires_in=-timedelta(minutes=1))

    response = other_client.post(HOLDS_URL, hold_body(sailing, cabin_402))

    assert response.status_code == 200
    overdue.refresh_from_db()
    assert overdue.status == HoldStatus.EXPIRED


@pytest.mark.parametrize('problem, field, message', [
    ('archived sailing', 'sailing_id', 'The sailing is archived'),
    ('departed sailing', 'sailing_id', None),
    ('archived cabin', 'cabin_id', 'The cabin is archived'),
    ('cabin of another ship', 'cabin_id', 'No cabin of the sailing\'s ship with this id'),
])
def test_only_current_cabins_on_sailings_yet_to_depart_can_be_held(holder_client, season, sailing, cabin_402,
                                                                   problem, field, message):
    cabin = cabin_402
    if problem == 'archived sailing':
        Sailing.objects.filter(id=sailing.id).update(is_archived=True)
    elif problem == 'departed sailing':
        Sailing.objects.filter(id=sailing.id).update(departure_date=timezone.localdate() - timedelta(days=1))
    elif problem == 'archived cabin':
        Cabin.objects.filter(id=cabin.id).update(is_archived=True)
    else:
        cabin = Cabin.objects.create(ship=Ship.objects.create(name='Ship B'), number='1', name='Cabin 1',
                                     category=cabin_402.category)

    response = holder_client.post(HOLDS_URL, hold_body(sailing, cabin))

    assert response.status_code == 422
    error = response.json()['errors'][0]
    assert error['field'] == field
    assert message is None or error['message'] == message


def test_a_retry_with_the_same_key_returns_the_first_hold(holder_client, sailing, cabin_401, cabin_402):
    headers = {'Idempotency-Key': 'a6d1c0f2-4b6e-4a55-9f3c-2b7f2c1d8e90'}

    first = holder_client.post(HOLDS_URL, hold_body(sailing, cabin_402), headers=headers)
    retry = holder_client.post(HOLDS_URL, hold_body(sailing, cabin_402), headers=headers)
    other_cabin = holder_client.post(HOLDS_URL, hold_body(sailing, cabin_401), headers=headers)

    assert retry.status_code == 200
    assert retry.json()['id'] == first.json()['id']
    assert other_cabin.json()['type'] == 'IDEMPOTENT_REPLAY'
    assert Hold.objects.count() == 1


# -- Status

def test_a_hold_past_its_expiry_is_reported_expired(holder_client, holder, sailing, cabin_401, cabin_402):
    live = add_hold(sailing, cabin_401, holder)
    overdue = add_hold(sailing, cabin_402, holder, expires_in=-timedelta(minutes=1))

    def listed(status):
        return [hold['id'] for hold in holder_client.get(f'{HOLDS_URL}?status={status}').json()['items']]

    assert holder_client.get(f'{HOLDS_URL}/{overdue.id}').json()['status'] == 'expired'
    assert listed('active') == [str(live.id)]
    assert listed('expired') == [str(overdue.id)]


# -- Extending

def test_extending_adds_the_extension_time_to_the_expiry(holder_client, holder, sailing, cabin_402):
    hold = add_hold(sailing, cabin_402, holder)

    response = holder_client.post(f'{HOLDS_URL}/{hold.id}/extend')

    assert response.status_code == 200
    assert response.json()['extension_count'] == 1
    extended = Hold.objects.get()
    assert extended.expires_at == hold.expires_at + timedelta(minutes=1440)


def test_a_hold_extends_as_often_as_the_settings_allow(holder_client, holder, sailing, cabin_402):
    hold = add_hold(sailing, cabin_402, holder)
    holder_client.post(f'{HOLDS_URL}/{hold.id}/extend')

    response = holder_client.post(f'{HOLDS_URL}/{hold.id}/extend')

    assert response.status_code == 409
    assert response.json()['type'] == 'EXTENSION_LIMIT_REACHED'


def test_no_extensions_when_the_settings_turn_them_off(holder_client, holder, sailing, cabin_402):
    ReserveSetting.objects.update(allow_extensions=False)
    hold = add_hold(sailing, cabin_402, holder)

    assert holder_client.post(f'{HOLDS_URL}/{hold.id}/extend').json()['type'] == 'EXTENSION_LIMIT_REACHED'


def test_only_the_holder_extends(other_client, holder, sailing, cabin_402):
    hold = add_hold(sailing, cabin_402, holder)

    assert other_client.post(f'{HOLDS_URL}/{hold.id}/extend').status_code == 403


@pytest.mark.parametrize('action', ['extend', 'release'])
def test_an_ended_hold_cannot_be_extended_or_released(holder_client, holder, sailing, cabin_402, action):
    hold = add_hold(sailing, cabin_402, holder, expires_in=-timedelta(minutes=1))

    response = holder_client.post(f'{HOLDS_URL}/{hold.id}/{action}')

    assert response.status_code == 409
    assert response.json()['type'] == 'HOLD_NOT_ACTIVE'


# -- Releasing

def test_the_holder_releases_their_hold(holder_client, holder, other, sailing, cabin_402):
    hold = add_hold(sailing, cabin_402, holder)
    waiting = ReleaseRequest.objects.create(hold=hold, requested_by=other)

    response = holder_client.post(f'{HOLDS_URL}/{hold.id}/release')

    assert response.json()['status'] == 'released'
    waiting.refresh_from_db()
    assert waiting.status == ReleaseRequestStatus.CLOSED  # nothing left to release


def test_holding_and_releasing_are_announced_in_real_time(holder_client, holder, sailing, cabin_402,
                                                         django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        hold_id = holder_client.post(HOLDS_URL, hold_body(sailing, cabin_402)).json()['id']
        holder_client.post(f'{HOLDS_URL}/{hold_id}/release')
    cabin = {'sailing_id': str(sailing.id), 'cabin_id': str(cabin_402.id), 'uc_ref': 'UC20214568'}
    assert published(f'sailing:{sailing.id}') == [
        ('hold.created', {'hold_id': hold_id, **cabin}),
        ('cabin.status.changed', {**cabin, 'prev': 'available', 'new': 'reserved'}),
        ('hold.released', {'hold_id': hold_id, **cabin}),
        ('cabin.status.changed', {**cabin, 'prev': 'reserved', 'new': 'available'}),
    ]
    assert published(f'ship:{sailing.ship_id}') == published(f'sailing:{sailing.id}')
    assert {event['by_user']['id'] for event in realtime.events_after(f'sailing:{sailing.id}')} == {str(holder.id)}


def test_releasing_someone_elses_hold_needs_permission(other_client, make_user, holder, sailing, cabin_402):
    hold = add_hold(sailing, cabin_402, holder)
    supervisor = ApiClient(make_user(permissions=[*SALES, 'selling.release_any']))

    assert other_client.post(f'{HOLDS_URL}/{hold.id}/release').status_code == 403
    assert supervisor.post(f'{HOLDS_URL}/{hold.id}/release').json()['status'] == 'released'
