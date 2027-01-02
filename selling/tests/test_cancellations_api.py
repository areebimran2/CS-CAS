"""
Tests for cancelling a booking (spec I4). Cabin 402 is booked for two passengers, B2C, at EUR 2,500 (cost of sale
2,000) under spec.html 7's tiered policy, which has non-refundable services.
"""
from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from catalogs.models import CancellationPolicy, CancellationPolicyTier, CustomCost
from common.enums import BookingStatus
from common.testing import ApiClient, published
from pricing.models import CabinCost, CabinCostCustom
from reports.models import AuditLog
from seasons_sailings.models import Sailing
from selling.models import Booking
from selling.tests.conftest import price

BOOKINGS_URL = '/api/bookings'


@pytest.fixture
def book(holder_client, sailing, cabin_402, policy):
    """Book cabin 402 on a sailing departing `days_out` days from today; returns the booking's id."""
    price(sailing, cabin_402)

    def book(days_out=40, cancellation_policy=policy):
        Sailing.objects.filter(id=sailing.id).update(departure_date=timezone.localdate() + timedelta(days=days_out))
        response = holder_client.post(BOOKINGS_URL, {
            'mode': 'direct', 'sailing_id': str(sailing.id), 'cabin_id': str(cabin_402.id), 'uc_ref': 'UC20214568',
            'occupancy': '2-pax', 'channel': 'b2c', 'cancellation_policy_id': str(cancellation_policy.id),
            'acknowledge_policy': True})
        assert response.status_code == 200, response.json()
        return response.json()['id']
    return book


def quote(client, booking_id):
    return client.get(f'{BOOKINGS_URL}/{booking_id}/cancel/quote')


def cancel(client, booking_id, amount, currency='EUR', reason='Family emergency'):
    return client.post(f'{BOOKINGS_URL}/{booking_id}/cancel',
                       {'charge': {'amount': amount, 'currency': currency}, 'reason': reason})


# -- Quoting

@pytest.mark.parametrize('days_out, tier_starts, charge', [
    (40, 31, '1875.0000'),  # Plain_Spec T2: cancelling at 40 days out selects the 75% tier
    (100, 90, '625.0000'),
    (130, 120, '250.0000'),
    (10, 0, '2500.0000'),
])
def test_the_quote_applies_the_tier_for_the_days_out(holder_client, book, days_out, tier_starts, charge):
    body = quote(holder_client, book(days_out)).json()

    assert (body['days_out'], body['tier']['min_days'], body['charge']) == (
        days_out, tier_starts, {'amount': charge, 'currency': 'EUR'})
    assert (body['policy_name'], body['total']['amount'], body['cos']['amount']) == (
        'Standard', '2500.0000', '2000.0000')


def test_non_refundable_services_are_the_bookings_custom_costs(holder_client, sailing, cabin_402, book):
    port_fees = CustomCost.objects.create(key='port_fees', label='Port fees', mode='fixed', applies_to='per_cabin')
    CabinCostCustom.objects.create(sailing=sailing, cabin=cabin_402, custom_cost=port_fees, value='50',
                                   currency='EUR')

    body = quote(holder_client, book(40)).json()

    # Sold at (2,000 + 50) × 1.25 = 2,562.50: the port fees in full, plus 75% of the total.
    assert (body['non_refundable_services']['amount'], body['tier_charge']['amount'], body['charge']['amount']) == (
        '50.0000', '1921.8750', '1971.8750')


def test_the_quote_uses_the_policy_as_the_client_acknowledged_it(holder_client, book, policy):
    booking_id = book(40)
    CancellationPolicyTier.objects.filter(policy=policy, min_days=31).update(value='0.9000')

    assert quote(holder_client, booking_id).json()['charge']['amount'] == '1875.0000'


def test_a_charge_on_the_cost_of_sale(holder_client, book):
    by_cost = CancellationPolicy.objects.create(name='By cost')
    CancellationPolicyTier.objects.create(policy=by_cost, min_days=0, max_days=365, charge_type='percent_cos',
                                          value='0.5000')

    assert quote(holder_client, book(40, by_cost)).json()['charge']['amount'] == '1000.0000'


def test_a_departed_sailing_cannot_be_cancelled(holder_client, sailing, book):
    booking_id = book(40)
    Sailing.objects.filter(id=sailing.id).update(departure_date=timezone.localdate() - timedelta(days=1))

    assert quote(holder_client, booking_id).status_code == 422
    assert cancel(holder_client, booking_id, '1875.00').status_code == 422


# -- Cancelling

def test_cancelling_with_the_quoted_charge(holder_client, holder, book):
    booking_id = book(40)

    response = cancel(holder_client, booking_id, '1875.00')  # as shown, to 2 decimal places

    assert response.status_code == 200
    body = response.json()
    assert body['status'] == 'cancelled'
    assert body['cancellation']['charge'] == {'amount': '1875.0000', 'currency': 'EUR'}
    assert (body['cancellation']['cancelled_by_id'], body['cancellation']['reason']) == (
        str(holder.id), 'Family emergency')


def test_the_calculation_goes_in_the_audit_log(holder_client, holder, book):
    booking_id = book(40)

    cancel(holder_client, booking_id, '1875.00')

    entry = AuditLog.objects.get(entity='booking', entity_id=booking_id)
    assert (entry.action, entry.actor_id, entry.before) == ('cancel', holder.id, {'status': 'active'})
    assert entry.after['quote']['tier']['min_days'] == 31
    assert entry.after['quote']['charge'] == {'amount': '1875.0000', 'currency': 'EUR'}
    assert entry.after['entered'] == {'amount': '1875.00', 'currency': 'EUR'}


@pytest.mark.parametrize('amount, currency, field', [('1800.00', 'EUR', 'charge.amount'),
                                                     ('1875.00', 'GBP', 'charge.currency')])
def test_the_entered_charge_must_be_the_quoted_one(holder_client, book, amount, currency, field):
    booking_id = book(40)

    response = cancel(holder_client, booking_id, amount, currency)

    assert response.status_code == 422
    assert response.json()['errors'][0]['field'] == field
    assert Booking.objects.get(id=booking_id).status == BookingStatus.ACTIVE


def test_a_cancelled_booking_cannot_be_cancelled_again(holder_client, book):
    booking_id = book(40)
    cancel(holder_client, booking_id, '1875.00')

    assert quote(holder_client, booking_id).json()['type'] == 'BOOKING_CANCELLED'
    assert cancel(holder_client, booking_id, '1875.00').json()['type'] == 'BOOKING_CANCELLED'


def test_the_cabin_can_be_sold_again_at_once(holder_client, other_client, sailing, cabin_402, book):
    cancel(holder_client, book(40), '1875.00')

    availability = other_client.get(f'/api/sailings/{sailing.id}/availability').json()
    hold = other_client.post('/api/holds', {'sailing_id': str(sailing.id), 'cabin_id': str(cabin_402.id),
                                            'uc_ref': 'UC2'})

    assert availability[0]['status'] == 'available'
    assert hold.status_code == 200


def test_cancelling_is_announced_in_real_time(holder_client, sailing, cabin_402, book,
                                              django_capture_on_commit_callbacks):
    booking_id = book(40)
    with django_capture_on_commit_callbacks(execute=True):
        cancel(holder_client, booking_id, '1875.00')
    cabin = {'sailing_id': str(sailing.id), 'cabin_id': str(cabin_402.id), 'uc_ref': 'UC20214568'}
    assert published(f'sailing:{sailing.id}') == [
        ('booking.cancelled', {'booking_id': booking_id, **cabin}),
        ('cabin.status.changed', {**cabin, 'prev': 'booked', 'new': 'available'}),
    ]


def test_cancelling_needs_permission(make_user, book):
    viewer = ApiClient(make_user(permissions=['selling.view']))

    assert cancel(viewer, book(40), '1875.00').status_code == 403


# -- The email to Sales

def test_sales_are_emailed_that_the_cabin_is_available(django_capture_on_commit_callbacks, holder_client, other,
                                                       make_user, book):
    """Plain_Spec T2: the "Cabin available" email goes to Sales automatically, with the price now."""
    booking_id = book(40)
    opted_out = make_user(permissions=['selling.reserve'], email='quiet@example.com')
    opted_out.preferences.notify_cabin_avail = False
    opted_out.preferences.save()
    make_user(permissions=['selling.view'], email='viewer@example.com')  # doesn't sell cabins

    with django_capture_on_commit_callbacks(execute=True):
        cancel(holder_client, booking_id, '1875.00')

    assert len(mail.outbox) == 1
    email = mail.outbox[0]
    assert (email.to, email.bcc) == ([], ['holder@example.com', 'other@example.com'])
    assert 'Cabin 402 is available on Ship A' in email.subject
    assert '2 passengers, B2C: 2500.00 EUR' in email.body


def test_the_email_says_when_the_cabin_has_no_price(django_capture_on_commit_callbacks, holder_client, book):
    booking_id = book(40)
    CabinCost.objects.all().delete()

    with django_capture_on_commit_callbacks(execute=True):
        cancel(holder_client, booking_id, '1875.00')

    assert 'It has no price on this sailing yet.' in mail.outbox[0].body
