from typing import List

from ninja import Query, Router

from common import realtime
from common.access import requires
from realtime.schemas import EventOut, EventsQuery
from realtime.services import rooms

router = Router(tags=['O2. Real-time Events'])


@router.get('', response=List[EventOut])
@requires('realtime.subscribe')
def list_events(request, query: Query[EventsQuery]):
    """
    Returns the events sent to a room after the event `after`, oldest first: the fallback for clients that can't keep
    the WebSocket at /ws open (docs/realtime.md). Poll with the id of the last event received. Rooms of sailings need
    `sailings.view`, and of ships `ships.view` (403); `company` and your own `user:` room need nothing more. Events
    are kept for 10 minutes: an `after` older than that responds 410 `EVENTS_EXPIRED`, so reload what you show and
    poll without `after`.
    """
    rooms.check_access(request.auth, query.room)
    show_names = request.auth.has_perm('lock.view_names')
    return [realtime.visible_to(event, show_names) for event in realtime.events_after(query.room, query.after)]
