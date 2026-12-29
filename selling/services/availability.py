"""Cabin availability on a sailing: what colours the interactive cabin map (spec I2), in three queries."""
from common.enums import BookingStatus, CabinAvailability
from selling.models import Booking, Hold
from ships_cabins.models import Cabin


def sailing_availability(sailing) -> list:
    """Each current cabin of the sailing's ship, by number: booked, reserved (a live hold) or available."""
    cabins = Cabin.objects.filter(ship_id=sailing.ship_id, is_archived=False).order_by('number')
    holds = {hold.cabin_id: hold for hold in Hold.objects.live().filter(sailing=sailing)}
    bookings = {booking.cabin_id: booking
                for booking in Booking.objects.filter(sailing=sailing, status=BookingStatus.ACTIVE)}
    return [_availability(cabin, holds.get(cabin.id), bookings.get(cabin.id)) for cabin in cabins]


def _availability(cabin, hold, booking) -> dict:
    if booking:
        status = CabinAvailability.BOOKED
    elif hold:
        status = CabinAvailability.RESERVED
    else:
        status = CabinAvailability.AVAILABLE
    return {'cabin_id': cabin.id, 'status': status, 'hold': hold, 'booking': booking}
