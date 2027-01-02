"""
Who is viewing each sailing (spec.html 8: "presence counts per sailing"; Plain_Spec O: "presence (who's viewing)").

A socket subscribed to a sailing's room is viewing the sailing (realtime/consumers.py tells this module). Each such
socket is a member of the sailing's Redis sorted set, scored by when it was last seen; its heartbeat keeps it there.
One not seen for LOCK_TTL_SECONDS no longer counts, so a socket whose server stopped doesn't count for ever. A user
viewing a sailing in several tabs counts once.

Each change is announced to the sailing's room (presence.viewing): the number of users viewing it, and who they are.
"""
import json
import time

from django.conf import settings

from common import realtime, redis


def member(user, socket: str) -> str:
    """How a socket is kept in the sets: its user, and its channel name, so that each tab is a member of its own."""
    return json.dumps({'socket': socket, **realtime.person(user)})


def join(room: str, member: str) -> None:
    """The socket starts viewing the room's sailing. Everyone in the room hears who is viewing it, the socket too."""
    _seen(room, member)
    _announce(room)


def leave(room: str, member: str) -> None:
    """The socket stops viewing the room's sailing."""
    if redis.client().zrem(_key(room), member):
        _announce(room)


def still_viewing(room: str, member: str) -> None:
    """
    The socket's heartbeat: it is still viewing. Sockets not seen for too long are dropped meanwhile. It's announced
    if either changes who is there: one dropped, or this socket back after being dropped itself.
    """
    back = _seen(room, member)
    dropped = redis.client().zremrangebyscore(_key(room), '-inf', _too_long_ago())
    if back or dropped:
        _announce(room)


def viewing(room: str) -> list:
    """The users viewing the room's sailing, each once, in the order they came."""
    users = {}
    for socket in redis.client().zrangebyscore(_key(room), _too_long_ago(), '+inf'):
        user = json.loads(socket)
        users.setdefault(user['id'], {'id': user['id'], 'name': user['name']})
    return list(users.values())


def _announce(room) -> None:
    users = viewing(room)
    realtime.publish('presence.viewing', [room], {'sailing_id': room.split(':')[1], 'count': len(users),
                                                  'users': users})


def _seen(room, member) -> bool:
    """Record that the socket was seen now. True if it wasn't a member already."""
    key = _key(room)
    with redis.client().pipeline() as pipeline:
        pipeline.zadd(key, {member: time.time()})
        pipeline.expire(key, settings.LOCK_TTL_SECONDS)  # a sailing nobody has viewed for that long is forgotten
        added, _ = pipeline.execute()
    return bool(added)


def _too_long_ago() -> float:
    return time.time() - settings.LOCK_TTL_SECONDS


def _key(room) -> str:
    return redis.key('presence', room)  # cscas:presence:sailing:{id}
