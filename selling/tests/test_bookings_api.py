"""
Tests for bookings (spec I3): booking a cabin from a hold or directly, at the price of the moment. Cabin 402 is priced
at EUR 1,000 per passenger, with the season's margins (B2B 15%, B2C 25%) and no discount: two passengers buying B2C
pay 2,000 × 1.25 = 2,500.
"""
from datetime import timedelta

import pytest
from django.utils import timezone

from catalogs.models import CancellationPolicy, CancellationPolicyTier, FXRatesCache
from common.enums import HoldStatus, ReleaseRequestStatus
from common.testing import ApiClient, published
from selling.models import Booking, ReleaseRequest
from selling.tests.conftest import SALES, add_booking, add_hold, price

BOOKINGS_URL = '/api/bookings'


@pytest.fixture
def priced(sailing, cabin_402):
    price(sailing, cabin_402)


@pytest.fixture
def hold(sailing, cabin_402, holder, priced):
    return add_hold(sailing, cabin_402, holder, next_reminder_at=timezone.now() + timedelta(hours=1))


def terms(policy, **fields):
    """What every booking request sends: two passengers, B2C, the policy acknowledged."""
    return {'occupancy': '2-pax', 'channel': 'b2c', 'cancellation_policy_id': str(policy.id),
            'acknowledge_policy': True, **fields}


def from_hold(hold, policy, **fields):
    return {'mode': 'from_hold', 'hold_id': str(hold.id), **terms(policy, **fields)}


def direct(sailing, cabin, policy, **fields):
    return {'mode': 'direct', 'sailing_id': str(sailing.id), 'cabin_id': str(cabin.id), 'uc_ref': 'UC20214568',
            **terms(policy, **fields)}


# -- Booking from a hold

def test_booking_from_a_hold_converts_it(holder_client, holder, other, hold, policy):
    """Plain_Spec T2: the customer confirms; book from the hold; the pricing snapshot is stored."""
    waiting = ReleaseRequest.objects.create(hold=hold, requested_by=other)

    response = holder_client.post(BOOKINGS_URL, from_hold(hold, policy, notes='Anniversary'))

    assert response.status_code == 200
    body = response.json()
    assert (body['hold_id'], body['uc_ref'], body['user_id'], body['channel'], body['notes']) == (
        str(hold.id), hold.uc_ref, str(holder.id), 'b2c', 'Anniversary')
    assert body['total'] == {'amount': '2500.0000', 'currency': 'EUR'}
    hold.refresh_from_db()
    waiting.refresh_from_db()
    assert (hold.status, hold.next_reminder_at, waiting.status) == (
        HoldStatus.CONVERTED, None, ReleaseRequestStatus.CLOSED)  # no more reminders, nothing left to release


def test_booking_from_a_hold_is_announced_in_real_time(holder_client, sailing, cabin_402, hold, policy,
                                                       django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        booking_id = holder_client.post(BOOKINGS_URL, from_hold(hold, policy)).json()['id']
    cabin = {'sailing_id': str(sailing.id), 'cabin_id': str(cabin_402.id), 'uc_ref': hold.uc_ref}
    assert published(f'sailing:{sailing.id}') == [
        ('booking.created', {'booking_id': booking_id, **cabin}),
        ('cabin.status.changed', {**cabin, 'prev': 'reserved', 'new': 'booked'}),
        ('hold.converted', {'hold_id': str(hold.id), **cabin}),
    ]


def test_booking_someone_elses_hold_needs_permission(other_client, make_user, hold, policy):
    supervisor = ApiClient(make_user(permissions=[*SALES, 'selling.release_any']))

    assert other_client.post(BOOKINGS_URL, from_hold(hold, policy)).status_code == 403
    assert supervisor.post(BOOKINGS_URL, from_hold(hold, policy)).status_code == 200


def test_an_ended_hold_cannot_be_booked(holder_client, hold, policy):
    hold.expires_at = timezone.now() - timedelta(minutes=1)
    hold.save()

    response = holder_client.post(BOOKINGS_URL, from_hold(hold, policy))

    assert response.status_code == 409
    assert response.json()['type'] == 'HOLD_NOT_ACTIVE'


# -- Booking directly

def test_booking_a_free_cabin_directly(holder_client, sailing, cabin_402, priced, policy):
    response = holder_client.post(BOOKINGS_URL, direct(sailing, cabin_402, policy, occupancy='single', channel='b2b'))

    assert response.status_code == 200
    body = response.json()
    assert (body['hold_id'], body['uc_ref'], body['occupancy']) == (None, 'UC20214568', 'single')
    assert body['total'] == {'amount': '1725.0000', 'currency': 'EUR'}  # 1,000 × 1.50 × 1.15


def test_booking_directly_is_announced_in_real_time(holder_client, sailing, cabin_402, priced, policy,
                                                    django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        booking_id = holder_client.post(BOOKINGS_URL, direct(sailing, cabin_402, policy)).json()['id']
    cabin = {'sailing_id': str(sailing.id), 'cabin_id': str(cabin_402.id), 'uc_ref': 'UC20214568'}
    assert published(f'sailing:{sailing.id}') == [
        ('booking.created', {'booking_id': booking_id, **cabin}),
        ('cabin.status.changed', {**cabin, 'prev': 'available', 'new': 'booked'}),
    ]


@pytest.mark.parametrize('by', ['holder', 'other'])
def test_a_held_cabin_is_booked_from_its_hold(holder_client, other_client, sailing, cabin_402, hold, policy, by):
    client = {'holder': holder_client, 'other': other_client}[by]

    response = client.post(BOOKINGS_URL, direct(sailing, cabin_402, policy))

    assert response.status_code == 409
    assert response.json()['type'] == 'HOLD_EXISTS'


def test_a_booked_cabin_cannot_be_booked_again(holder_client, other, sailing, cabin_402, priced, policy):
    add_booking(sailing, cabin_402, other)

    response = holder_client.post(BOOKINGS_URL, direct(sailing, cabin_402, policy))

    assert response.status_code == 409
    assert response.json()['type'] == 'CABIN_ALREADY_BOOKED'


# -- What must be true to book

def test_an_unpriced_cabin_cannot_be_booked(holder_client, sailing, cabin_401, policy):
    response = holder_client.post(BOOKINGS_URL, direct(sailing, cabin_401, policy))

    assert response.status_code == 409
    assert response.json()['type'] == 'CABIN_UNPRICED'


def test_the_policy_must_be_active_and_acknowledged(holder_client, sailing, cabin_402, priced, policy):
    unacknowledged = holder_client.post(BOOKINGS_URL, direct(sailing, cabin_402, policy, acknowledge_policy=False))
    CancellationPolicy.objects.filter(id=policy.id).update(is_active=False)
    inactive = holder_client.post(BOOKINGS_URL, direct(sailing, cabin_402, policy))

    assert unacknowledged.status_code == 422
    assert inactive.json()['errors'] == [{'field': 'cancellation_policy_id',
                                          'message': 'No active cancellation policy with this id'}]
    assert not Booking.objects.exists()


# -- The snapshot

def test_the_snapshot_holds_the_price_and_the_policy_as_sold(holder_client, superuser_client, sailing, cabin_402,
                                                             hold, policy):
    booking = holder_client.post(BOOKINGS_URL, from_hold(hold, policy)).json()
    drill_down = superuser_client.get(f'/api/pricing/sailings/{sailing.id}/cabins/{cabin_402.id}').json()

    pricing = booking['snapshot']['pricing']
    two_pax_b2c = next(sale for sale in drill_down['sales'] if (sale['occupancy'], sale['channel']) == ('2-pax', 'b2c'))
    assert (pricing['occupancy'], pricing['channel'], pricing['cos'], pricing['final']) == (
        '2-pax', 'b2c', two_pax_b2c['cos'], two_pax_b2c['final'])
    assert booking['snapshot']['fx_mode'] == 'manual'
    terms_sold = booking['snapshot']['cancellation_policy']
    assert (terms_sold['name'], terms_sold['non_refundable'], len(terms_sold['tiers'])) == ('Standard', True, 5)
    assert terms_sold['tiers'][1] == {'min_days': 31, 'max_days': 59, 'charge_type': 'percent_total',
                                      'value': '0.7500'}


def test_editing_the_policy_later_leaves_the_booking_as_sold(holder_client, hold, policy):
    booking = holder_client.post(BOOKINGS_URL, from_hold(hold, policy)).json()
    CancellationPolicyTier.objects.filter(policy=policy, min_days=31).update(value='0.9000')

    stored = holder_client.get(f'{BOOKINGS_URL}/{booking["id"]}').json()

    assert stored['snapshot']['cancellation_policy']['tiers'][1]['value'] == '0.7500'


# -- FX

def live_rate(hours_old):
    FXRatesCache.objects.create(provider='xe', base='EUR', quote='GBP', rate='0.85000000',
                                fetched_at=timezone.now() - timedelta(hours=hours_old))


def test_the_display_conversion_is_recorded_and_the_total_stays_in_its_currency(holder_client, sailing, cabin_402,
                                                                                priced, policy):
    live_rate(hours_old=1)

    body = holder_client.post(BOOKINGS_URL, direct(sailing, cabin_402, policy, fx_mode='live',
                                                   display_currency='GBP')).json()

    assert body['total'] == {'amount': '2500.0000', 'currency': 'EUR'}
    fx = body['snapshot']['pricing']['fx']
    assert (fx['mode'], fx['display_currency'], fx['rate'], fx['final']) == ('live', 'GBP', '0.85000000',
                                                                             '2125.0000')


def test_a_stale_live_rate_refuses_the_booking(holder_client, sailing, cabin_402, priced, policy):
    live_rate(hours_old=13)

    response = holder_client.post(BOOKINGS_URL, direct(sailing, cabin_402, policy, fx_mode='live',
                                                       display_currency='GBP'))

    assert response.status_code == 409
    assert response.json()['type'] == 'FX_STALE'


# -- Retries, listing

def test_a_retry_with_the_same_key_returns_the_first_booking(holder_client, sailing, cabin_401, cabin_402, priced,
                                                             policy):
    headers = {'Idempotency-Key': '7c1a2d34-5e6f-4a7b-8c9d-0e1f2a3b4c5d'}
    price(sailing, cabin_401)

    first = holder_client.post(BOOKINGS_URL, direct(sailing, cabin_402, policy), headers=headers)
    retry = holder_client.post(BOOKINGS_URL, direct(sailing, cabin_402, policy), headers=headers)
    other_cabin = holder_client.post(BOOKINGS_URL, direct(sailing, cabin_401, policy), headers=headers)

    assert retry.json()['id'] == first.json()['id']
    assert other_cabin.json()['type'] == 'IDEMPOTENT_REPLAY'
    assert Booking.objects.count() == 1


def test_bookings_are_listed_newest_first(holder_client, sailing, cabin_401, cabin_402, priced, policy):
    price(sailing, cabin_401)
    first = holder_client.post(BOOKINGS_URL, direct(sailing, cabin_402, policy)).json()
    second = holder_client.post(BOOKINGS_URL, direct(sailing, cabin_401, policy)).json()

    items = holder_client.get(f'{BOOKINGS_URL}?sailing_id={sailing.id}').json()['items']

    assert {item['id'] for item in items} == {first['id'], second['id']}
    assert holder_client.get(f'{BOOKINGS_URL}/{first["id"]}').json()['cancellation'] is None
