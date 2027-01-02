"""Tests for discounts and flash sales (spec J): creating, editing, activating and deactivating them."""
from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from catalogs.models import CabinCategory
from common.enums import DiscountStatus
from common.testing import ApiClient, published
from discounts.models import Discount
from discounts.tests.conftest import add_discount, october_boost, priced
from seasons_sailings.models import Sailing
from ships_cabins.models import Cabin

DISCOUNTS_URL = '/api/discounts'


def sale(client, sailing, cabin, occupancy='2-pax', channel='b2c'):
    """One entry of the cabin's pricing drill-down: its rack, discount, floor and final sale."""
    sales = client.get(f'/api/pricing/sailings/{sailing.id}/cabins/{cabin.id}').json()['sales']
    return next(entry for entry in sales if (entry['occupancy'], entry['channel']) == (occupancy, channel))


# -- Plain_Spec T3: the flash sale

def test_october_boost_lowers_premium_b2c_prices_within_the_floor(manager_client, sailing, premium, cabin_401,
                                                                  cabin_501):
    response = manager_client.post(DISCOUNTS_URL, october_boost(sailing, premium))

    assert response.status_code == 200
    body = response.json()
    assert (body['status'], body['currency'], body['min_margin_b2b'], body['min_margin_b2c']) == (
        'active', None, '0.0500', '0.1000')  # it started now; the floors default from the policy
    assert body['scope'] == {'sailing_ids': [str(sailing.id)], 'category_ids': [str(premium.id)], 'cabin_ids': []}

    # 2,000 × 1.25 = 2,500 rack; 20% off proposes 2,000; the 10% B2C floor raises it to 2,200.
    premium_b2c = sale(manager_client, sailing, cabin_401)
    assert (premium_b2c['rack'], premium_b2c['proposed'], premium_b2c['final'], premium_b2c['floor_applied']) == (
        '2500.0000', '2000.0000', '2200.0000', True)
    assert premium_b2c['discount']['name'] == 'October Boost'
    assert sale(manager_client, sailing, cabin_401, channel='b2b')['discount'] is None  # B2C only
    assert sale(manager_client, sailing, cabin_501)['discount'] is None  # a Suite


# -- What a discount must be

@pytest.mark.parametrize('fields, field', [
    ({'scope': {}}, 'scope'),
    ({'kind': 'fixed'}, 'currency'),  # a fixed amount needs a currency
    ({'currency': 'EUR'}, 'currency'),  # a percentage has none
    ({'value': '1.5'}, 'value'),
])
def test_invalid_discounts_are_refused(manager_client, sailing, premium, fields, field):
    response = manager_client.post(DISCOUNTS_URL, october_boost(sailing, premium, **fields))

    assert response.status_code == 422
    assert field in [error.get('field', error.get('loc', [''])[-1]) for error in response.json()['errors']]


def test_a_discount_cannot_end_in_the_past(manager_client, sailing, premium):
    yesterday = timezone.now() - timedelta(days=1)
    body = october_boost(sailing, premium, starts_at=(yesterday - timedelta(days=1)).isoformat(),
                         ends_at=yesterday.isoformat())

    assert manager_client.post(DISCOUNTS_URL, body).json()['errors'] == [
        {'field': 'ends_at', 'message': 'Must be in the future'}]


def test_the_scope_must_be_current(manager_client, sailing, premium):
    Sailing.objects.filter(id=sailing.id).update(is_archived=True)
    CabinCategory.objects.filter(id=premium.id).update(is_active=False)

    response = manager_client.post(DISCOUNTS_URL, october_boost(sailing, premium))

    assert [error['field'] for error in response.json()['errors']] == ['scope.sailing_ids[0]',
                                                                        'scope.category_ids[0]']
    assert not Discount.objects.exists()


def test_a_fixed_discount_applies_only_to_prices_in_its_currency(manager_client, sailing, premium, cabin_401):
    in_pounds = priced(Cabin.objects.create(ship=sailing.ship, number='402', name='Cabin 402', category=premium),
                       sailing, currency='GBP')

    manager_client.post(DISCOUNTS_URL, october_boost(sailing, premium, kind='fixed', value='100', currency='EUR'))

    assert sale(manager_client, sailing, cabin_401)['proposed'] == '2400.0000'  # EUR 2,500 − 100
    assert sale(manager_client, sailing, in_pounds)['discount'] is None


# -- Editing

def test_a_discount_that_has_not_started_can_change_anything(manager_client, sailing, premium, cabin_401):
    discount = add_discount(sailing, starts_in=timedelta(days=1))
    later = timezone.now() + timedelta(days=2)
    body = october_boost(sailing, premium, value='0.15', starts_at=later.isoformat(),
                         ends_at=(later + timedelta(days=1)).isoformat())

    response = manager_client.put(f'{DISCOUNTS_URL}/{discount.id}', body)

    assert response.status_code == 200
    assert (response.json()['value'], response.json()['scope']['category_ids']) == ('0.15', [str(premium.id)])


def test_a_running_discount_can_be_extended_but_not_repriced(manager_client, sailing, premium):
    created = manager_client.post(DISCOUNTS_URL, october_boost(sailing, premium)).json()
    later = (timezone.now() + timedelta(days=5)).isoformat()
    extended = {**october_boost(sailing, premium), 'starts_at': created['starts_at'], 'ends_at': later,
                'name': 'October Boost, extended'}

    accepted = manager_client.put(f'{DISCOUNTS_URL}/{created["id"]}', extended)
    refused = manager_client.put(f'{DISCOUNTS_URL}/{created["id"]}', {**extended, 'value': '0.30'})

    assert accepted.status_code == 200
    assert accepted.json()['name'] == 'October Boost, extended'
    assert refused.status_code == 409
    assert refused.json()['type'] == 'DISCOUNT_ACTIVE'
    assert refused.json()['errors'] == [{'field': 'value', 'message': 'Can\'t change while the discount is running'}]


@pytest.mark.parametrize('status', [DiscountStatus.ENDED, DiscountStatus.CANCELLED])
def test_a_discount_that_is_over_cannot_change(manager_client, sailing, premium, status):
    discount = add_discount(sailing, starts_in=timedelta(days=1), status=status)

    for response in [manager_client.put(f'{DISCOUNTS_URL}/{discount.id}', october_boost(sailing, premium)),
                     manager_client.post(f'{DISCOUNTS_URL}/{discount.id}/activate'),
                     manager_client.post(f'{DISCOUNTS_URL}/{discount.id}/deactivate')]:
        assert response.status_code == 409
        assert response.json()['type'] == 'DISCOUNT_ENDED'


# -- Activating and deactivating

def test_activating_starts_the_discount_now_and_announces_it(django_capture_on_commit_callbacks, manager_client,
                                                             sailing, sales):
    discount = add_discount(sailing, starts_in=timedelta(days=1))

    with django_capture_on_commit_callbacks(execute=True):
        body = manager_client.post(f'{DISCOUNTS_URL}/{discount.id}/activate').json()

    assert body['status'] == 'active'
    discount.refresh_from_db()
    assert (discount.status, discount.starts_at <= timezone.now()) == (DiscountStatus.ACTIVE, True)
    assert [email.subject for email in mail.outbox] == ['Flash sale: Flash sale, 10% off B2B and B2C prices']
    assert [event for event, _ in published('company')] == ['discount.activated']


def test_activating_a_running_discount_changes_nothing(django_capture_on_commit_callbacks, manager_client, sailing,
                                                       sales):
    discount = add_discount(sailing, starts_in=-timedelta(hours=1), status=DiscountStatus.ACTIVE)

    with django_capture_on_commit_callbacks(execute=True):
        manager_client.post(f'{DISCOUNTS_URL}/{discount.id}/activate')

    assert Discount.objects.get(id=discount.id).starts_at == discount.starts_at
    assert mail.outbox == []


def test_deactivating_a_running_discount_ends_it_now_and_announces_it(django_capture_on_commit_callbacks,
                                                                      manager_client, sailing, sales):
    discount = add_discount(sailing, starts_in=-timedelta(hours=1), status=DiscountStatus.ACTIVE)

    with django_capture_on_commit_callbacks(execute=True):
        body = manager_client.post(f'{DISCOUNTS_URL}/{discount.id}/deactivate').json()

    assert body['status'] == 'cancelled'
    assert Discount.objects.get(id=discount.id).ends_at <= timezone.now()  # when it really stopped
    assert [email.subject for email in mail.outbox] == ['Flash sale ended: Flash sale']
    assert [event for event, _ in published('company')] == ['discount.deactivated']


def test_deactivating_a_discount_that_has_not_started_cancels_it_quietly(django_capture_on_commit_callbacks,
                                                                         manager_client, sailing, sales):
    discount = add_discount(sailing, starts_in=timedelta(days=1))

    with django_capture_on_commit_callbacks(execute=True):
        manager_client.post(f'{DISCOUNTS_URL}/{discount.id}/deactivate')

    assert Discount.objects.get(id=discount.id).ends_at == discount.ends_at
    assert mail.outbox == []
    assert published('company') == []


def test_activating_needs_its_own_permission(make_user, sailing):
    discount = add_discount(sailing, starts_in=timedelta(days=1))
    editor = ApiClient(make_user(permissions=['discounts.view', 'discounts.edit']))

    assert editor.post(f'{DISCOUNTS_URL}/{discount.id}/activate').status_code == 403


# -- Status

def test_the_status_follows_the_window_before_the_sweep_records_it(manager_client, sailing):
    upcoming = add_discount(sailing, starts_in=timedelta(days=1))
    running = add_discount(sailing, starts_in=-timedelta(hours=1))  # still stored as scheduled
    over = add_discount(sailing, starts_in=-timedelta(days=5), lasts=timedelta(days=1))

    def listed(status):
        return [item['id'] for item in manager_client.get(f'{DISCOUNTS_URL}?status={status}').json()['items']]

    assert manager_client.get(f'{DISCOUNTS_URL}/{running.id}').json()['status'] == 'active'
    assert (listed('scheduled'), listed('active'), listed('ended')) == (
        [str(upcoming.id)], [str(running.id)], [str(over.id)])
