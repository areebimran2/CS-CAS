"""
Collaborative locks (spec.html 8: "Soft lock ... TTL 60s; heartbeat 10s; auto-release on expiry. Admins can
override; previous holder gets banner"). A user who opens an edit screen locks what it edits, so others see who is
editing it. Locks are advisory: they never stop a save.

What can be locked, who may lock it, and which rooms hear about its lock:
- `cabin:{sailing_id}:{cabin_id}`: a cabin on a sailing (sailings.view); the sailing's and its ship's rooms;
- `cabin_map:{map_id}`: a cabin map (ships.view); its ship's room;
- `discount:{discount_id}`: a discount (discounts.view); the company room.

A lock is a Redis key that expires after LOCK_TTL_SECONDS, unless the holder's heartbeat renews it. So the lock of a
user who closed the screen or lost their connection goes by itself. Taking, releasing and overriding a lock are
announced (lock.acquired, lock.released, lock.stolen). Redis says nothing when a key expires, so every lock is also
kept in EXPIRIES, scored by its expiry, and a sweep every few seconds announces the locks gone (lock.expired).

A lock is read and then changed in two steps. Someone else could take it in between only if it expired at that very
moment, and as locks are advisory, that is left to the next heartbeat to find (409 LOCK_LOST).
"""
import json
import time
from datetime import UTC, datetime, timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.serializers.json import DjangoJSONEncoder
from django.utils import timezone

from common import realtime, redis
from common.dates import display_moment
from common.exceptions import LockedError, LockLostError, NotFoundError, PermissionDeniedError, ValidationFailedError
from discounts.models import Discount
from seasons_sailings.models import Sailing
from ships_cabins.models import Cabin, CabinMap

EXPIRIES = redis.key('lock-expiries')  # the resource of every lock, scored by when the lock expires


def acquire_lock(user, resource: str, reason: str = None) -> dict:
    """Lock the resource for the user, or renew the lock they hold (its reason stays). 409 LOCKED if another does."""
    rooms = _rooms_of(user, resource)
    lock = _new_lock(user, resource, reason)
    held = _decode(_save(lock, nx=True, get=True))  # saved only if nobody holds it; returns the lock there was
    if held is None:
        _track(resource, lock['expires_at'])
        realtime.publish('lock.acquired', rooms, _event_data(lock), by=user)
        return lock
    if _holds(user, held):
        return renew_lock(user, resource)
    who = held['held_by']['name'] if user.has_perm('lock.view_names') else 'Someone'
    since = display_moment(datetime.fromisoformat(held['since']))
    raise LockedError(detail=f'{who} has been editing this since {since}.')


def renew_lock(user, resource: str) -> dict:
    """The heartbeat: keep the user's lock for another LOCK_TTL_SECONDS. 409 LOCK_LOST if it expired or was taken."""
    lock = _read(resource)
    if _holds(user, lock):
        lock = {**lock, 'expires_at': _expiry()}
        if _save(lock, xx=True):  # not if it has just expired
            _track(resource, lock['expires_at'])
            return lock
    raise LockLostError(detail='The lock expired or was overridden. Lock it again (POST /api/locks) to go on editing; '
                               'someone may have changed it meanwhile.')


def release_lock(user, resource: str) -> None:
    """Remove the user's lock on the resource. Someone else's lock, or none, is left as it is."""
    rooms = _rooms_of(user, resource)
    lock = _read(resource)
    if _holds(user, lock):
        with redis.client().pipeline() as pipeline:
            pipeline.delete(_key(resource))
            pipeline.zrem(EXPIRIES, resource)
            pipeline.execute()
        realtime.publish('lock.released', rooms, _event_data(lock), by=user)


def override_lock(user, resource: str, reason: str = None) -> dict:
    """Take the resource's lock, whoever holds it (lock.override). The holder is told (lock.stolen to their room)."""
    rooms = _rooms_of(user, resource)
    lock = _new_lock(user, resource, reason)
    held = _decode(_save(lock, get=True))
    _track(resource, lock['expires_at'])
    if held and not _holds(user, held):
        realtime.publish('lock.stolen', [realtime.user_room(held['held_by']['id'])], _event_data(lock), by=user)
    realtime.publish('lock.acquired', rooms, _event_data(lock), by=user)
    return lock


def find_locks(user, *, sailing_id=None, resource=None) -> list:
    """The locks on the cabins of a sailing, or the lock on one resource (if it has one)."""
    if resource:
        _rooms_of(user, resource)
        pattern = _key(resource)
    else:
        _require(user, 'sailings.view')
        _find(Sailing, sailing_id)
        pattern = _key(f'cabin:{sailing_id}:*')
    client = redis.client()
    keys = sorted(client.scan_iter(match=pattern))
    return [json.loads(lock) for lock in client.mget(keys) if lock] if keys else []  # those not expired meanwhile


def announce_expiries() -> int:
    """
    Announce the locks that expired since the last sweep (lock.expired), once each. Returns how many were announced.
    """
    client = redis.client()
    announced = 0
    for resource, expired_at in client.zrangebyscore(EXPIRIES, '-inf', time.time(), withscores=True):
        if not client.zrem(EXPIRIES, resource):  # another sweep has it
            continue
        if lock := _read(resource):  # not gone from Redis yet (by a moment), or renewed or taken again meanwhile
            _track(resource, datetime.fromisoformat(lock['expires_at']))
            continue
        try:
            rooms = _rooms_of(None, resource)
        except NotFoundError:  # what it locked is gone, so nobody shows the lock
            continue
        realtime.publish('lock.expired', rooms,
                         {'resource': resource, 'expires_at': datetime.fromtimestamp(expired_at, UTC)})
        announced += 1
    return announced


# -- What can be locked

def _rooms_of(user, resource: str) -> list:
    """
    The rooms that hear about the resource's lock. The user must be allowed to view what it names (403), and it must
    exist (404). The sweep acts for no user (None), and needs no permission.
    """
    match resource.split(':'):
        case ['cabin', sailing_id, cabin_id]:
            _require(user, 'sailings.view')
            sailing = _find(Sailing, sailing_id)
            _find(Cabin, cabin_id, ship_id=sailing.ship_id)  # a cabin of the sailing's ship
            return realtime.sailing_rooms(sailing)
        case ['cabin_map', map_id]:
            _require(user, 'ships.view')
            return [realtime.ship_room(_find(CabinMap, map_id).ship_id)]
        case ['discount', discount_id]:
            _require(user, 'discounts.view')
            _find(Discount, discount_id)
            return [realtime.COMPANY]
    raise ValidationFailedError(errors=[{'field': 'resource', 'message': (
        'One of cabin:{sailing_id}:{cabin_id}, cabin_map:{map_id} or discount:{discount_id}')}])


def _require(user, permission) -> None:
    if user is not None and not user.has_perm(permission):
        raise PermissionDeniedError(detail=f'Locking it requires the permission: {permission}')


def _find(model, record_id, **filters):
    try:
        record = model.objects.filter(id=record_id, **filters).first()
    except ValidationError:  # not a uuid
        record = None
    if record is None:
        raise NotFoundError(detail=f'No {model._meta.verbose_name} with id {record_id}.')
    return record


# -- Locks in Redis

def _new_lock(user, resource, reason) -> dict:
    return {'resource': resource, 'held_by': realtime.person(user), 'since': timezone.now(),
            'expires_at': _expiry(), 'reason': reason}


def _holds(user, lock) -> bool:
    return lock is not None and lock['held_by']['id'] == str(user.id)


def _read(resource):
    return _decode(redis.client().get(_key(resource)))


def _decode(stored):
    return stored and json.loads(stored)


def _save(lock, **options):
    """Store the lock for LOCK_TTL_SECONDS. `options` are Redis SET's: nx (only if none), xx (only if one), get."""
    stored = json.dumps(lock, cls=DjangoJSONEncoder)  # times as the API and the events show them
    return redis.client().set(_key(lock['resource']), stored, ex=settings.LOCK_TTL_SECONDS, **options)


def _track(resource, expires_at: datetime) -> None:
    """Keep when the resource's lock expires in EXPIRIES, for the sweep."""
    redis.client().zadd(EXPIRIES, {resource: expires_at.timestamp()})


def _key(resource) -> str:
    return redis.key('lock', resource)


def _expiry():
    return timezone.now() + timedelta(seconds=settings.LOCK_TTL_SECONDS)


def _event_data(lock) -> dict:
    """What lock events say. The holder is the event's by_user (for lock.stolen, the user who took it)."""
    return {'resource': lock['resource'], 'since': lock['since'], 'expires_at': lock['expires_at'],
            'reason': lock['reason']}
