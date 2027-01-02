"""
The WebSocket at /ws, which sends real-time events. docs/realtime.md describes it for clients.

A socket signs in by sending an access token within SIGN_IN_SECONDS, and is then in the `company` room and its
user's room. It subscribes to sailing and ship rooms, and is sent every event published to a room it is in
(common/realtime.py publishes them). Sending a new token before the last one expires keeps the socket open.

A socket in a sailing's room is viewing the sailing, and its heartbeat, every LOCK_HEARTBEAT_SECONDS, says it still is
(realtime/services/presence.py).

The socket runs async, so the checks that read the database run in a thread, with database_sync_to_async.
"""
import asyncio
import json
import re

from asgiref.sync import sync_to_async
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.conf import settings
from django.utils import timezone

from common import realtime
from common.access import token_user
from common.exceptions import APIBaseError, EventsExpiredError, PermissionDeniedError
from realtime.services import presence, rooms

SIGN_IN_SECONDS = 10  # how long a new socket has to sign in


class EventsConsumer(AsyncJsonWebsocketConsumer):

    async def connect(self):
        self.user = None
        self.show_names = False  # whether the user may see who made each change (lock.view_names)
        self.rooms = set()
        self.member = None  # the socket in the presence of the sailings it views
        self.closer = None  # closes the socket when the time to sign in is up, or the token expires
        await self.accept()
        self.close_in(SIGN_IN_SECONDS)

    async def disconnect(self, code):
        if self.closer:
            self.closer.cancel()
        await self.update_presence(presence.leave, self.rooms)
        for room in self.rooms:
            await self.channel_layer.group_discard(realtime.group_name(room), self.channel_name)

    async def receive(self, text_data=None, bytes_data=None):
        try:
            message = json.loads(text_data)
        except (TypeError, ValueError):  # a binary frame, or text that isn't JSON
            message = None
        await self.receive_json(message)

    async def receive_json(self, message):
        match message:
            case {'type': 'auth', 'token': str(token)}:
                await self.sign_in(token)
            case _ if self.user is None:
                await self.close(code=4401)  # the first message must sign in
            case {'type': 'subscribe', 'room': str(room)} if _is_event_id_or_none(message.get('after')):
                await self.subscribe(room, message.get('after'))
            case {'type': 'unsubscribe', 'room': str(room)}:
                await self.unsubscribe(room)
            case {'type': 'heartbeat'}:
                await self.update_presence(presence.still_viewing, self.rooms)
            case _:
                await self.error('INVALID_MESSAGE', 'Send auth {token}, subscribe {room, after?}, unsubscribe {room} '
                                                    'or heartbeat (docs/realtime.md).')

    async def sign_in(self, token):
        """Sign in, or renew the sign-in with a new token of the same user, whose access is checked again."""
        try:
            user, expires_at, show_names = await _signed_in(token)
        except APIBaseError as exc:  # 401 for a bad or expired token or a suspended user, 403 for no permission
            return await self.close(code=4000 + exc.status)
        if self.user and user.id != self.user.id:
            return await self.close(code=4401)
        if self.user is None:
            self.member = presence.member(user, self.channel_name)
            for room in (realtime.COMPANY, realtime.user_room(user.id)):
                await self.join(room)
        self.user, self.show_names = user, show_names
        self.close_in((expires_at - timezone.now()).total_seconds())
        await self.send_json({'type': 'ready', 'user_id': str(user.id), 'rooms': sorted(self.rooms),
                              'heartbeat_seconds': settings.LOCK_HEARTBEAT_SECONDS})

    async def subscribe(self, room, after):
        """Join the room, then send the events the client missed in it since the event `after`, if given."""
        if room not in self.rooms and len(self.rooms) >= settings.WS_MAX_ROOMS_PER_USER:
            return await self.error('TOO_MANY_ROOMS', f'A socket can be in at most {settings.WS_MAX_ROOMS_PER_USER} '
                                                      f'rooms. Unsubscribe from some first.', room)
        try:
            await database_sync_to_async(rooms.check_access)(self.user, room)
        except APIBaseError as exc:
            return await self.error(exc.type, exc.detail, room)
        await self.join(room)
        await self.send_json({'type': 'subscribed', 'room': room})
        if after:
            await self.replay(room, after)
        await self.update_presence(presence.join, [room])

    async def replay(self, room, after):
        try:
            missed = await sync_to_async(realtime.events_after)(room, after)
        except EventsExpiredError as exc:
            return await self.error(exc.type, exc.detail, room)
        for event in missed:
            await self.send_json(realtime.visible_to(event, self.show_names))

    async def unsubscribe(self, room):
        if room in self.rooms:
            self.rooms.remove(room)
            await self.channel_layer.group_discard(realtime.group_name(room), self.channel_name)
            await self.update_presence(presence.leave, [room])
        await self.send_json({'type': 'unsubscribed', 'room': room})

    async def room_event(self, message):
        """An event published to a room the socket is in (common/realtime.py sends these as 'room.event')."""
        event = message['event']
        if event['room'] in self.rooms:  # not one sent just before the client unsubscribed
            await self.send_json(realtime.visible_to(event, self.show_names))

    async def join(self, room):
        self.rooms.add(room)
        await self.channel_layer.group_add(realtime.group_name(room), self.channel_name)

    async def update_presence(self, change, rooms):
        """Tell presence that the socket started viewing, stopped viewing or still views the sailings among `rooms`."""
        for room in list(rooms):
            if room.startswith('sailing:'):  # only sailings keep presence
                await sync_to_async(change)(room, self.member)

    async def error(self, code, message, room=None):
        await self.send_json({'type': 'error', 'code': code, 'message': message, 'room': room})

    def close_in(self, seconds):
        """Close the socket with 4401 after `seconds`, unless this is called again first."""
        if self.closer:
            self.closer.cancel()
        self.closer = asyncio.create_task(self._close_after(seconds))

    async def _close_after(self, seconds):
        await asyncio.sleep(seconds)
        await self.close(code=4401)


@database_sync_to_async
def _signed_in(token):
    """The token's user, when the token expires, and whether the user may see names. Needs realtime.subscribe."""
    user, expires_at = token_user(token)
    if not user.has_perm('realtime.subscribe'):
        raise PermissionDeniedError(detail='Requires the permission: realtime.subscribe')
    return user, expires_at, user.has_perm('lock.view_names')


def _is_event_id_or_none(value) -> bool:
    return value is None or (isinstance(value, str) and re.fullmatch(realtime.EVENT_ID, value) is not None)
