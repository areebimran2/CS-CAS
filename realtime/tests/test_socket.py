"""
The WebSocket at /ws (realtime/consumers.py): signing in, subscribing to rooms, and receiving their events.

The socket reads the database in another thread, which sees only committed data, so these tests commit theirs
(transaction=True). The seed data is restored afterwards.
"""
import json
import time
import uuid
from contextlib import asynccontextmanager
from datetime import timedelta

import pytest
from asgiref.sync import sync_to_async
from channels.testing import WebsocketCommunicator
from ninja_jwt.tokens import AccessToken

from common import realtime, redis
from cs_cas.asgi import application
from realtime import consumers

pytestmark = [pytest.mark.asyncio, pytest.mark.django_db(transaction=True, serialized_rollback=True)]

publish = sync_to_async(realtime.publish)
history = sync_to_async(realtime.events_after)


@sync_to_async
def take_permissions(user):
    user.roles.get().permissions.clear()


# Users are made by fixtures, which run outside the async test.

@pytest.fixture
def someone_else(make_user):
    return make_user(permissions=['realtime.subscribe'])


@pytest.fixture
def name_reader(make_user):
    return make_user(permissions=['realtime.subscribe', 'sailings.view', 'lock.view_names'])


@pytest.fixture
def not_a_listener(make_user):
    return make_user(permissions=['sailings.view'])


def token(user, seconds=300) -> str:
    access = AccessToken.for_user(user)
    access.set_exp(lifetime=timedelta(seconds=seconds))
    return str(access)


@asynccontextmanager
async def socket(user=None):
    """A socket connected to /ws, and signed in as `user` if one is given."""
    ws = WebsocketCommunicator(application, '/ws')
    connected, _ = await ws.connect()
    assert connected
    if user:
        await ws.send_json_to({'type': 'auth', 'token': token(user)})
        assert (await ws.receive_json_from())['type'] == 'ready'
    try:
        yield ws
    finally:
        await ws.disconnect()


async def subscribe(ws, room, **fields) -> dict:
    await ws.send_json_to({'type': 'subscribe', 'room': room, **fields})
    return await ws.receive_json_from()


async def close_code(ws) -> int:
    message = await ws.receive_output(timeout=3)
    assert message['type'] == 'websocket.close'
    return message['code']


# -- Signing in

async def test_signing_in_joins_the_company_room_and_the_users_own(listener):
    async with socket() as ws:
        await ws.send_json_to({'type': 'auth', 'token': token(listener)})
        assert await ws.receive_json_from() == {
            'type': 'ready', 'user_id': str(listener.id), 'rooms': ['company', f'user:{listener.id}'],
            'heartbeat_seconds': 10}


async def test_a_socket_that_does_not_sign_in_in_time_is_closed(monkeypatch):
    monkeypatch.setattr(consumers, 'SIGN_IN_SECONDS', 0.1)
    async with socket() as ws:
        assert await close_code(ws) == 4401


@pytest.mark.parametrize('message', [
    {'type': 'subscribe', 'room': 'company'},
    {'type': 'auth', 'token': 'not-a-token'},
    {'type': 'auth'},
])
async def test_the_first_message_must_sign_in_with_a_valid_token(message):
    async with socket() as ws:
        await ws.send_json_to(message)
        assert await close_code(ws) == 4401


async def test_signing_in_needs_realtime_subscribe(not_a_listener):
    async with socket() as ws:
        await ws.send_json_to({'type': 'auth', 'token': token(not_a_listener)})
        assert await close_code(ws) == 4403


async def test_the_socket_closes_when_its_token_expires(listener):
    async with socket() as ws:
        await ws.send_json_to({'type': 'auth', 'token': token(listener, seconds=2)})
        await ws.receive_json_from()
        assert await close_code(ws) == 4401


async def test_a_new_token_keeps_the_socket_open(listener):
    async with socket() as ws:
        await ws.send_json_to({'type': 'auth', 'token': token(listener, seconds=2)})
        await ws.receive_json_from()
        await ws.send_json_to({'type': 'auth', 'token': token(listener)})
        assert (await ws.receive_json_from())['type'] == 'ready'
        assert await ws.receive_nothing(timeout=2.5)  # past the first token's expiry


async def test_a_new_token_must_be_the_same_users(listener, someone_else):
    async with socket(listener) as ws:
        await ws.send_json_to({'type': 'auth', 'token': token(someone_else)})
        assert await close_code(ws) == 4401


async def test_a_new_token_checks_the_permission_again(listener):
    async with socket(listener) as ws:
        await take_permissions(listener)
        await ws.send_json_to({'type': 'auth', 'token': token(listener)})
        assert await close_code(ws) == 4403


# -- Rooms and events

async def test_a_socket_receives_the_events_of_the_rooms_it_subscribed_to(listener, sailing):
    room = f'sailing:{sailing.id}'
    async with socket(listener) as ws:
        assert await subscribe(ws, room) == {'type': 'subscribed', 'room': room}
        assert (await ws.receive_json_from())['type'] == 'presence.viewing'  # see Presence below
        await publish('hold.created', [room], {'hold_id': 'h1'})
        event = await ws.receive_json_from()
        assert (event['type'], event['room'], event['data'], event['by_user']) == (
            'hold.created', room, {'hold_id': 'h1'}, None)
        assert event['id'] == (await history(room))[-1]['id']


async def test_after_unsubscribing_a_socket_receives_no_more_of_the_rooms_events(listener, sailing):
    room = f'sailing:{sailing.id}'
    async with socket(listener) as ws:
        await subscribe(ws, room)
        await ws.receive_json_from()  # presence.viewing
        await ws.send_json_to({'type': 'unsubscribe', 'room': room})
        assert await ws.receive_json_from() == {'type': 'unsubscribed', 'room': room}
        await publish('hold.created', [room], {})
        assert await ws.receive_nothing()


@pytest.mark.parametrize('room, code', [
    ('ship:{ship_id}', 'PERMISSION_DENIED'),  # the listener may view sailings, not ships
    ('user:{someone}', 'PERMISSION_DENIED'),
    ('sailing:{someone}', 'NOT_FOUND'),
    ('sailing:5', 'NOT_FOUND'),
    ('anything', 'NOT_FOUND'),
])
async def test_subscribing_needs_the_rooms_permission_and_a_room_that_exists(listener, sailing, room, code):
    room = room.format(ship_id=sailing.ship_id, someone=uuid.uuid4())
    async with socket(listener) as ws:
        answer = await subscribe(ws, room)
        assert (answer['type'], answer['code'], answer['room']) == ('error', code, room)


async def test_a_socket_may_be_in_only_so_many_rooms(listener, sailing, settings):
    settings.WS_MAX_ROOMS_PER_USER = 2  # the company room and the user's own
    async with socket(listener) as ws:
        assert (await subscribe(ws, f'sailing:{sailing.id}'))['code'] == 'TOO_MANY_ROOMS'
        assert (await subscribe(ws, 'company'))['type'] == 'subscribed'  # already in it


async def test_names_are_shown_only_to_users_who_may_see_them(listener, name_reader):
    async with socket(listener) as ws, socket(name_reader) as names_ws:
        await publish('discount.activated', ['company'], {}, by=listener)
        assert (await ws.receive_json_from())['by_user'] == {'id': str(listener.id), 'name': None}
        assert (await names_ws.receive_json_from())['by_user'] == {
            'id': str(listener.id), 'name': f'{listener.first_name} {listener.last_name}'}


async def test_subscribing_after_an_event_sends_the_events_since(listener, sailing):
    room = f'sailing:{sailing.id}'
    for number in range(3):
        await publish('pricing.updated', [room], {'number': number})
    first = (await history(room))[0]
    async with socket(listener) as ws:
        assert (await subscribe(ws, room, after=first['id']))['type'] == 'subscribed'
        assert [(await ws.receive_json_from())['data'] for _ in range(2)] == [{'number': 1}, {'number': 2}]


async def test_subscribing_after_an_event_no_longer_kept_says_so(listener, sailing):
    room = f'sailing:{sailing.id}'
    async with socket(listener) as ws:
        assert (await subscribe(ws, room, after='1-0'))['type'] == 'subscribed'
        assert (await ws.receive_json_from())['code'] == 'EVENTS_EXPIRED'


@pytest.mark.parametrize('message', [
    'not json',
    '{"type": "subscribe"}',
    '{"type": "subscribe", "room": "company", "after": "yesterday"}',
    '{"type": "dance"}',
])
async def test_messages_the_socket_does_not_understand_are_refused(listener, message):
    async with socket(listener) as ws:
        await ws.send_to(text_data=message)
        assert (await ws.receive_json_from())['code'] == 'INVALID_MESSAGE'


# -- Presence

async def viewing(ws) -> dict:
    """The next presence.viewing the socket receives: its count, and the ids and names of who is viewing."""
    event = await ws.receive_json_from()
    assert event['type'] == 'presence.viewing'
    return {'count': event['data']['count'], 'users': [(user['id'], user['name']) for user in event['data']['users']]}


def full_name(user) -> str:
    return f'{user.first_name} {user.last_name}'


@sync_to_async
def last_seen_long_ago(room, user):
    """Make the user's sockets in the room look as if they haven't been seen for an hour."""
    key = redis.key('presence', room)
    for member in redis.client().zrange(key, 0, -1):
        if json.loads(member)['id'] == str(user.id):
            redis.client().zadd(key, {member: time.time() - 3600})


async def test_a_sailings_room_hears_who_is_viewing_it(listener, name_reader, sailing):
    room = f'sailing:{sailing.id}'
    async with socket(listener) as ws, socket(name_reader) as names_ws:
        await subscribe(ws, room)
        assert await viewing(ws) == {'count': 1, 'users': [(str(listener.id), None)]}
        await subscribe(names_ws, room)
        assert await viewing(ws) == {'count': 2, 'users': [(str(listener.id), None), (str(name_reader.id), None)]}
        assert await viewing(names_ws) == {'count': 2, 'users': [(str(listener.id), full_name(listener)),
                                                                 (str(name_reader.id), full_name(name_reader))]}


async def test_a_user_viewing_in_two_tabs_counts_once(listener, sailing):
    room = f'sailing:{sailing.id}'
    async with socket(listener) as first_tab, socket(listener) as second_tab:
        await subscribe(first_tab, room)
        await viewing(first_tab)
        await subscribe(second_tab, room)
        assert (await viewing(first_tab))['count'] == 1


@pytest.mark.parametrize('how', ['unsubscribing', 'disconnecting'])
async def test_leaving_is_heard(listener, name_reader, sailing, how):
    room = f'sailing:{sailing.id}'
    async with socket(listener) as ws:
        await subscribe(ws, room)
        await viewing(ws)
        async with socket(name_reader) as leaving:
            await subscribe(leaving, room)
            assert (await viewing(ws))['count'] == 2
            if how == 'unsubscribing':
                await leaving.send_json_to({'type': 'unsubscribe', 'room': room})
        assert await viewing(ws) == {'count': 1, 'users': [(str(listener.id), None)]}
        assert await ws.receive_nothing()  # once, though it unsubscribed and then disconnected


async def test_a_socket_not_seen_for_too_long_no_longer_counts(listener, name_reader, sailing):
    room = f'sailing:{sailing.id}'
    async with socket(listener) as ws, socket(name_reader) as names_ws:
        await subscribe(ws, room)
        await viewing(ws)
        await subscribe(names_ws, room)
        await viewing(names_ws)
        await last_seen_long_ago(room, listener)
        await names_ws.send_json_to({'type': 'heartbeat'})
        assert await viewing(names_ws) == {'count': 1, 'users': [(str(name_reader.id), full_name(name_reader))]}


async def test_a_heartbeat_that_changes_nothing_is_not_announced(listener, sailing):
    async with socket(listener) as ws:
        await subscribe(ws, f'sailing:{sailing.id}')
        await viewing(ws)
        await ws.send_json_to({'type': 'heartbeat'})
        assert await ws.receive_nothing()


async def test_only_sailings_keep_presence(listener):
    async with socket(listener) as ws:
        assert (await subscribe(ws, 'company'))['type'] == 'subscribed'
        await ws.send_json_to({'type': 'heartbeat'})
        assert await ws.receive_nothing()
