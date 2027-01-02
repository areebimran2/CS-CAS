"""
The real-time events of holds and bookings (docs/realtime.md), sent to the rooms of their sailing and its ship once
the change commits.
"""
from common import realtime


def announce(event: str, record, *, by=None) -> None:
    """Publish `event` about a hold or booking: 'hold.created', 'booking.cancelled', ..."""
    kind = event.split('.')[0]  # 'hold' or 'booking'
    realtime.publish(event, realtime.sailing_rooms(record.sailing),
                     {f'{kind}_id': record.id, **_cabin(record)}, by=by)


def cabin_changed(record, prev, new, *, by=None) -> None:
    """Publish cabin.status.changed for the cabin of a hold or booking: from `prev` to `new` (CabinAvailability)."""
    realtime.publish('cabin.status.changed', realtime.sailing_rooms(record.sailing),
                     {**_cabin(record), 'prev': prev, 'new': new}, by=by)


def _cabin(record) -> dict:
    return {'sailing_id': record.sailing_id, 'cabin_id': record.cabin_id, 'uc_ref': record.uc_ref}
