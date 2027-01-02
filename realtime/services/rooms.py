"""
Who may listen to which room (common/realtime.py lists the rooms). The WebSocket checks each subscription with it, and
the polling endpoint each request.
"""
import uuid

from common import realtime
from common.exceptions import NotFoundError, PermissionDeniedError
from seasons_sailings.models import Sailing
from ships_cabins.models import Ship

# The rooms named after a record: the permission to listen to them, and the record's model.
RECORD_ROOMS = {
    'sailing': ('sailings.view', Sailing),
    'ship': ('ships.view', Ship),
}


def check_access(user, room: str) -> None:
    """
    Ensure the user may listen to the room: 403 PERMISSION_DENIED without its permission, or for another user's room,
    and 404 NOT_FOUND for a room that doesn't exist. Anyone may listen to `company` and to their own `user:` room.
    """
    if room in (realtime.COMPANY, realtime.user_room(user.id)):
        return
    kind, _, record_id = room.partition(':')
    if kind == 'user':
        raise PermissionDeniedError(detail='Only its own user may listen to a user room.')
    if kind not in RECORD_ROOMS or not _is_uuid(record_id):
        raise NotFoundError(detail=f'There is no room {room}.')
    permission, model = RECORD_ROOMS[kind]
    if not user.has_perm(permission):
        raise PermissionDeniedError(detail=f'Listening to a {kind} requires the permission: {permission}')
    if not model.objects.filter(id=record_id).exists():
        raise NotFoundError(detail=f'There is no {kind} {record_id}.')


def _is_uuid(text) -> bool:
    try:
        uuid.UUID(text)
    except ValueError:
        return False
    return True
