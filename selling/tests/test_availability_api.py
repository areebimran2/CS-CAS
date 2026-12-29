"""Tests for cabin availability on a sailing (spec I2): what colours the cabin map."""
from datetime import timedelta

from selling.tests.conftest import add_booking, add_hold
from ships_cabins.models import Cabin


def availability(client, sailing):
    response = client.get(f'/api/sailings/{sailing.id}/availability')
    assert response.status_code == 200
    return {cabin['cabin_id']: cabin for cabin in response.json()}


def test_each_cabin_is_available_reserved_or_booked(holder_client, holder, other, sailing, cabin_401, cabin_402):
    free = Cabin.objects.create(ship=cabin_401.ship, number='403', name='Cabin 403', category=cabin_401.category)
    hold = add_hold(sailing, cabin_401, holder)
    add_booking(sailing, cabin_402, other)

    cabins = availability(holder_client, sailing)

    assert {cabins[str(cabin.id)]['status'] for cabin in [cabin_401, cabin_402, free]} == {
        'reserved', 'booked', 'available'}
    assert cabins[str(cabin_401.id)]['hold']['user_id'] == str(holder.id)
    assert cabins[str(cabin_401.id)]['hold']['id'] == str(hold.id)
    assert cabins[str(cabin_402.id)]['booking']['user_id'] == str(other.id)


def test_a_hold_past_its_expiry_leaves_the_cabin_available(holder_client, holder, sailing, cabin_401):
    add_hold(sailing, cabin_401, holder, expires_in=-timedelta(minutes=1))

    cabin = availability(holder_client, sailing)[str(cabin_401.id)]

    assert (cabin['status'], cabin['hold']) == ('available', None)


def test_archived_cabins_are_left_out(holder_client, sailing, cabin_401, cabin_402):
    Cabin.objects.filter(id=cabin_402.id).update(is_archived=True)

    assert list(availability(holder_client, sailing)) == [str(cabin_401.id)]
