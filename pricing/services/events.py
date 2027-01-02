"""
The real-time event of a price change on a sailing (docs/realtime.md), sent to the rooms of the sailing and its ship
once the change commits. Clients reload the prices of the cabins it names.
"""
from common import realtime
from pricing.services.engine import round_amount


def prices_changed(sailing, *, cabin_ids=None, price=None, by=None) -> None:
    """
    Publish pricing.updated for the sailing: for the cabins in `cabin_ids`, or all of them when None (margins apply to
    every cabin). `price` is the bulk set or override that now prices them; None when one was removed, so they are
    priced by something else.
    """
    realtime.publish('pricing.updated', realtime.sailing_rooms(sailing), {
        'sailing_id': sailing.id,
        'affected_cabin_ids': cabin_ids,
        'summary': price and {
            'category_id': getattr(price, 'category_id', None),  # a bulk set's target; an override has none
            'deck': getattr(price, 'deck', None),
            'base_per_pax': round_amount(price.base_per_pax),  # to 4 places, as stored and as the API shows them
            'single_multiplier': round_amount(price.single_multiplier),
            'currency': price.currency,
        },
    }, by=by)
