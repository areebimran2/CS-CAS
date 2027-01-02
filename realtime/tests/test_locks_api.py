"""Collaborative locks (realtime/services/locks.py): /api/locks, and the lock events."""
import time
import uuid
from datetime import datetime, timedelta
from unittest.mock import ANY

import pytest
from django.utils import timezone

from catalogs.models import CabinCategory
from common import realtime, redis
from common.testing import ApiClient, published
from discounts.tests.conftest import add_discount
from realtime import tasks
from realtime.services import locks
from ships_cabins.models import Cabin, CabinMap, Ship

EDITOR = ['sailings.view', 'ships.view', 'discounts.view']


@pytest.fixture
def editor(make_user):
    return make_user(permissions=EDITOR)


@pytest.fixture
def colleague(make_user):
    return make_user(permissions=EDITOR)


@pytest.fixture
def admin(make_user):
    return make_user(permissions=[*EDITOR, 'lock.override', 'lock.view_names'])


def add_cabin(ship, number):
    return Cabin.objects.create(ship=ship, number=number, name=f'Cabin {number}',
                                category=CabinCategory.objects.get(name='Premium'))


@pytest.fixture
def cabin(sailing):
    return add_cabin(sailing.ship, '401')


@pytest.fixture
def resource(sailing, cabin):
    return f'cabin:{sailing.id}:{cabin.id}'


def lock(user, resource, path='', **fields):
    return ApiClient(user).post(f'/api/locks{path}', {'resource': resource, **fields})


def heartbeat(user, resource):
    return lock(user, resource, '/heartbeat')


def release(user, resource):
    return ApiClient(user).delete(f'/api/locks?resource={resource}')


def find(user, **params):
    return ApiClient(user).get('/api/locks', params)


def ttl(resource):
    return redis.client().ttl(redis.key('lock', resource))


# -- Locking

def test_a_lock_says_who_is_editing_and_until_when(editor, sailing, resource, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        response = lock(editor, resource, reason='Editing prices')
    assert response.status_code == 200
    body = response.json()
    assert (body['resource'], body['held_by'], body['reason'], body['heartbeat_seconds']) == (
        resource, {'id': str(editor.id), 'name': None}, 'Editing prices', 10)
    expires_at = datetime.fromisoformat(body['expires_at'])
    assert timezone.now() + timedelta(seconds=59) < expires_at <= timezone.now() + timedelta(seconds=60)
    assert ttl(resource) == 60
    assert published(f'sailing:{sailing.id}') == [('lock.acquired', {
        'resource': resource, 'since': body['since'], 'expires_at': body['expires_at'], 'reason': 'Editing prices'})]


def test_someone_elses_lock_is_refused(editor, colleague, admin, resource):
    lock(editor, resource)
    refused = lock(colleague, resource)
    assert (refused.status_code, refused.json()['type']) == (409, 'LOCKED')
    assert refused.json()['detail'].startswith('Someone has been editing this since ')
    assert lock(admin, resource).json()['detail'].startswith(f'{editor.first_name} {editor.last_name} has been')


def test_locking_again_renews_the_lock(editor, sailing, resource, django_capture_on_commit_callbacks):
    first = lock(editor, resource, reason='Editing prices').json()
    redis.client().expire(redis.key('lock', resource), 5)
    with django_capture_on_commit_callbacks(execute=True):
        again = lock(editor, resource, reason='Something else').json()
    assert (again['since'], again['reason'], ttl(resource)) == (first['since'], 'Editing prices', 60)
    assert published(f'sailing:{sailing.id}') == []  # still the same lock


def test_the_heartbeat_keeps_the_lock(editor, resource):
    lock(editor, resource)
    redis.client().expire(redis.key('lock', resource), 5)
    response = heartbeat(editor, resource)
    assert (response.status_code, ttl(resource)) == (200, 60)


@pytest.mark.parametrize('lost_by', ['expiry', 'someone_else'])
def test_the_heartbeat_of_a_lost_lock_is_refused(editor, colleague, resource, lost_by):
    lock(editor, resource)
    redis.client().delete(redis.key('lock', resource))
    if lost_by == 'someone_else':
        lock(colleague, resource)
    response = heartbeat(editor, resource)
    assert (response.status_code, response.json()['type']) == (409, 'LOCK_LOST')


def test_releasing_removes_only_your_own_lock(editor, colleague, sailing, resource,
                                              django_capture_on_commit_callbacks):
    lock(editor, resource)
    with django_capture_on_commit_callbacks(execute=True):
        assert release(colleague, resource).status_code == 204
        assert find(editor, resource=resource).json() != []
        assert release(editor, resource).status_code == 204
    assert find(editor, resource=resource).json() == []
    assert [event for event, _ in published(f'sailing:{sailing.id}')] == ['lock.released']


# -- Overriding

def test_overriding_takes_the_lock_and_tells_the_holder(editor, admin, sailing, resource,
                                                        django_capture_on_commit_callbacks):
    lock(editor, resource)
    with django_capture_on_commit_callbacks(execute=True):
        response = lock(admin, resource, '/override', reason='Urgent fix')
    assert response.json()['held_by'] == {'id': str(admin.id), 'name': f'{admin.first_name} {admin.last_name}'}
    assert [event for event, _ in published(f'user:{editor.id}')] == ['lock.stolen']
    assert [event for event, _ in published(f'sailing:{sailing.id}')] == ['lock.acquired']
    assert heartbeat(editor, resource).json()['type'] == 'LOCK_LOST'


def test_overriding_needs_permission(editor, colleague, resource):
    lock(editor, resource)
    assert lock(colleague, resource, '/override').status_code == 403


# -- Finding locks

def test_the_locks_on_a_sailings_cabins_are_listed(editor, colleague, sailing, cabin, resource):
    other_cabin = add_cabin(sailing.ship, '402')
    discount = f'discount:{add_discount(sailing, starts_in=timedelta(days=1)).id}'
    lock(editor, resource)
    lock(colleague, f'cabin:{sailing.id}:{other_cabin.id}')
    lock(editor, discount)
    assert sorted(found['resource'] for found in find(editor, sailing_id=sailing.id).json()) == sorted(
        [resource, f'cabin:{sailing.id}:{other_cabin.id}'])
    assert [found['resource'] for found in find(editor, resource=discount).json()] == [discount]


def test_the_holders_name_shows_only_with_lock_view_names(editor, admin, resource):
    lock(editor, resource)
    assert find(editor, resource=resource).json()[0]['held_by']['name'] is None
    assert find(admin, resource=resource).json()[0]['held_by']['name'] == f'{editor.first_name} {editor.last_name}'


@pytest.mark.parametrize('params', [{}, {'sailing_id': 'SAILING', 'resource': 'RESOURCE'}])
def test_finding_locks_needs_a_sailing_or_a_resource(editor, sailing, resource, params):
    params = {name: {'SAILING': sailing.id, 'RESOURCE': resource}[value] for name, value in params.items()}
    assert find(editor, **params).status_code == 422


# -- What can be locked

@pytest.fixture
def resources(sailing, resource):
    """A resource of each kind, and the rooms that hear about its lock."""
    cabin_map = CabinMap.objects.create(ship=sailing.ship, version=1)
    discount = add_discount(sailing, starts_in=timedelta(days=1))
    return {
        'cabin': (resource, [f'sailing:{sailing.id}', f'ship:{sailing.ship_id}']),
        'cabin_map': (f'cabin_map:{cabin_map.id}', [f'ship:{sailing.ship_id}']),
        'discount': (f'discount:{discount.id}', ['company']),
    }


@pytest.mark.parametrize('kind', ['cabin', 'cabin_map', 'discount'])
def test_each_lock_is_announced_to_the_rooms_of_what_it_locks(editor, sailing, resources, kind,
                                                              django_capture_on_commit_callbacks):
    resource, rooms = resources[kind]
    with django_capture_on_commit_callbacks(execute=True):
        lock(editor, resource)
    every_room = ['company', f'sailing:{sailing.id}', f'ship:{sailing.ship_id}']
    assert [room for room in every_room if published(room)] == rooms


@pytest.mark.parametrize('kind, permission', [
    ('cabin', 'sailings.view'), ('cabin_map', 'ships.view'), ('discount', 'discounts.view')])
def test_locking_needs_permission_to_view_what_it_locks(make_user, resources, kind, permission):
    user = make_user(permissions=[other for other in EDITOR if other != permission])
    assert lock(user, resources[kind][0]).status_code == 403


@pytest.mark.parametrize('resource, status', [
    ('cabin:{sailing_id}:{other_ships_cabin}', 404),
    ('cabin:{sailing_id}:{unknown}', 404),
    ('cabin_map:not-an-id', 404),
    ('discount:{unknown}', 404),
    ('sailing:{sailing_id}', 422),
])
def test_what_is_locked_must_exist(editor, sailing, resource, status):
    other_ships_cabin = add_cabin(Ship.objects.create(name='Ship B'), '401')
    resource = resource.format(sailing_id=sailing.id, other_ships_cabin=other_ships_cabin.id, unknown=uuid.uuid4())
    assert lock(editor, resource).status_code == status


# -- Expiry

@pytest.fixture
def sweep(django_capture_on_commit_callbacks):
    """Run the lock expiry sweep (realtime/tasks.py), sending its events."""
    def sweep():
        with django_capture_on_commit_callbacks(execute=True):
            return tasks.announce_lock_expiries()
    return sweep


def expire(resource, *, gone=True):
    """Make the lock's expiry a moment ago, and Redis remove it (as Redis does, unless `gone` is False)."""
    if gone:
        redis.client().delete(redis.key('lock', resource))
    redis.client().zadd(locks.EXPIRIES, {resource: time.time() - 1})


def test_an_expired_lock_is_announced_once(editor, sailing, resource, sweep):
    lock(editor, resource)
    expire(resource)
    assert (sweep(), sweep()) == (1, 0)
    assert published(f'sailing:{sailing.id}') == [('lock.expired', {'resource': resource, 'expires_at': ANY})]
    assert realtime.events_after(f'sailing:{sailing.id}')[0]['by_user'] is None


def test_a_lock_redis_still_holds_waits_for_the_next_sweep(editor, resource, sweep):
    lock(editor, resource)
    expire(resource, gone=False)  # Redis removes it a moment after its expiry, or it was renewed meanwhile
    assert sweep() == 0
    assert redis.client().zscore(locks.EXPIRIES, resource) is not None  # still followed
    expire(resource)
    assert sweep() == 1


def test_a_released_lock_is_not_announced_as_expired(editor, resource, sweep):
    lock(editor, resource)
    release(editor, resource)
    assert redis.client().zscore(locks.EXPIRIES, resource) is None
    assert sweep() == 0


def test_a_renewed_lock_expires_later(editor, resource, sweep):
    lock(editor, resource)
    expire(resource, gone=False)
    heartbeat(editor, resource)
    assert redis.client().zscore(locks.EXPIRIES, resource) > time.time() + 59
    assert sweep() == 0
