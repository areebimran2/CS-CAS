"""
Real-time events (spec.html 8). Services publish an event to rooms, and everyone listening to a room receives it: on
the WebSocket (realtime/consumers.py), or by polling `GET /api/realtime/events`. docs/realtime.md describes them for
clients. The rooms:
- `sailing:{id}`: holds, bookings, cabin statuses, prices and cabin locks on a sailing (listening needs
  sailings.view);
- `ship:{id}`: the same, for every sailing of the ship, and its cabin map locks (ships.view);
- `company`: discounts, and their locks. Every socket is in it;
- `user:{id}`: what is meant for one user, such as their lock being overridden. Their sockets are in it.

Each room keeps its recent events in a Redis stream, so a client that lost its connection can catch up: those of the
last HISTORY_SECONDS, and at most MAX_EVENTS. An event's id is its place in the stream ("1767225600000-0"), so later
events have greater ids.
"""
import json
import time

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.utils import timezone

from common import redis
from common.exceptions import EventsExpiredError

COMPANY = 'company'
HISTORY_SECONDS = 10 * 60
MAX_EVENTS = 1000
EVENT_ID = r'^\d+-\d+$'  # the form of an event id


def sailing_rooms(sailing) -> list:
    """The rooms that hear about a sailing: its own, and its ship's."""
    return [f'sailing:{sailing.id}', ship_room(sailing.ship_id)]


def ship_room(ship_id) -> str:
    return f'ship:{ship_id}'


def user_room(user_id) -> str:
    return f'user:{user_id}'


def person(user) -> dict:
    """How events and locks name a user."""
    return {'id': str(user.id), 'name': f'{user.first_name} {user.last_name}'}


def as_seen(someone, show_names: bool):
    """
    A person (or None) as a receiver sees them: without their name unless the receiver may see names
    (lock.view_names). Their id stays, so a client can tell its own user apart.
    """
    if someone is None or show_names:
        return someone
    return {**someone, 'name': None}


def group_name(room) -> str:
    """The room's channel layer group. Group names can't contain colons: 'sailing:5' is 'room.sailing.5'."""
    return f'room.{room.replace(":", ".")}'


def publish(event: str, rooms, data: dict, *, by=None) -> None:
    """
    Send an event to everyone in `rooms` once the current transaction commits, so nothing is sent for a change that
    is rolled back. `by` is the user who made the change (None for the background sweeps). A failure to send is
    logged, and doesn't affect the change.
    """
    message = json.dumps({
        'type': event,
        'ts': timezone.now(),
        'by_user': by and person(by),
        'data': data,
    }, cls=DjangoJSONEncoder)  # turns ids, dates and amounts into text now, while they are as the change left them
    rooms = list(dict.fromkeys(rooms))
    transaction.on_commit(lambda: _send(message, rooms), robust=True)


def events_after(room: str, after: str = None) -> list:
    """
    The events sent to `room` after the event with id `after`, oldest first; without `after`, every event still kept.
    Raises EventsExpiredError when some of them are no longer kept.
    """
    key = _history(room)
    oldest_kept = f'{int((time.time() - HISTORY_SECONDS) * 1000)}-0'
    if after is None:
        start = oldest_kept
    elif _place(after) < _place(oldest_kept) or _trimmed_after(key, after):
        raise EventsExpiredError(detail=f'Events in {room} are kept for {HISTORY_SECONDS // 60} minutes. Reload what '
                                        f'you show, then follow the events from the latest one.')
    else:
        start = f'({after}'  # "(" leaves out `after` itself
    return [_event(room, event_id, fields['message']) for event_id, fields in redis.client().xrange(key, min=start)]


def visible_to(event: dict, show_names: bool) -> dict:
    """The event as a receiver sees it: the people it names as as_seen gives them."""
    event = {**event, 'by_user': as_seen(event['by_user'], show_names)}
    if event['type'] == 'presence.viewing':
        event['data'] = {**event['data'], 'users': [as_seen(user, show_names) for user in event['data']['users']]}
    return event


def _send(message: str, rooms: list) -> None:
    """Keep the message in each room's history, then send it to the room, with the room and its id there."""
    group_send = async_to_sync(get_channel_layer().group_send)
    for room in rooms:
        key = _history(room)
        with redis.client().pipeline() as pipeline:
            pipeline.xadd(key, {'message': message}, maxlen=MAX_EVENTS, approximate=False)
            pipeline.expire(key, HISTORY_SECONDS)  # a room quiet for that long has nothing left to catch up on
            event_id, _ = pipeline.execute()
        group_send(group_name(room), {'type': 'room.event', 'event': _event(room, event_id, message)})


def _event(room, event_id, message) -> dict:
    return {'room': room, 'id': event_id, **json.loads(message)}


def _history(room) -> str:
    return redis.key('events', room)


def _place(event_id) -> tuple:
    """An event id as numbers, to compare: '1767225600000-1' is (1767225600000, 1)."""
    milliseconds, sequence = event_id.split('-')
    return int(milliseconds), int(sequence)


def _trimmed_after(key, after) -> bool:
    """Whether events after `after` may have been dropped to keep the history to MAX_EVENTS."""
    history = redis.client()
    if history.xlen(key) < MAX_EVENTS:
        return False
    [(oldest_id, _)] = history.xrange(key, count=1)
    return _place(oldest_id) > _place(after)
