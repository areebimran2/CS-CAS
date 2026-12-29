"""
The cancellation tier engine (spec2 section 7) on its own, with spec.html 7's tiers: more than 120 days out,
non-refundable services + 10% of the total; 90-119 days, + 25%; 60-89, + 50%; 31-59, + 75%; 0-30, 100% of the total.
"""
from decimal import Decimal

import pytest

from catalogs.services.cancellation_policies import cancellation_charge
from common.exceptions import ValidationFailedError

SPEC_TIERS = [
    {'min_days': 0, 'max_days': 30, 'charge_type': 'percent_total', 'value': '1.0000'},
    {'min_days': 31, 'max_days': 59, 'charge_type': 'percent_total', 'value': '0.7500'},
    {'min_days': 60, 'max_days': 89, 'charge_type': 'percent_total', 'value': '0.5000'},
    {'min_days': 90, 'max_days': 119, 'charge_type': 'percent_total', 'value': '0.2500'},
    {'min_days': 120, 'max_days': 365, 'charge_type': 'percent_total', 'value': '0.1000'},
]


def charge(days_out, *, tiers=SPEC_TIERS, non_refundable=False, total='2000', cos='1600', services='0'):
    return cancellation_charge(tiers, non_refundable=non_refundable, days_out=days_out, total=Decimal(total),
                               cos=Decimal(cos), services=Decimal(services))


@pytest.mark.parametrize('days_out, expected', [(10, '2000.0000'), (40, '1500.0000'), (75, '1000.0000'),
                                                 (100, '500.0000'), (130, '200.0000')])
def test_the_tier_for_the_days_out_charges_its_share_of_the_total(days_out, expected):
    """Plain_Spec T2: cancelling at 40 days out selects the 75% tier."""
    assert str(charge(days_out)['charge']) == expected


def test_non_refundable_services_are_charged_in_full_on_top_of_the_tier():
    result = charge(40, non_refundable=True, services='50')

    assert (str(result['tier_charge']), str(result['non_refundable_services']), str(result['charge'])) == (
        '1500.0000', '50.0000', '1550.0000')


def test_services_are_refunded_when_the_policy_does_not_flag_them():
    assert str(charge(40, services='50')['non_refundable_services']) == '0.0000'


def test_the_charge_is_limited_to_the_total():
    """The 0-30 day tier is "100% of total" (spec.html 7): non-refundable services can't add to it."""
    result = charge(10, non_refundable=True, services='50')

    assert (str(result['charge']), result['clamped']) == ('2000.0000', True)


@pytest.mark.parametrize('charge_type, value, expected', [('percent_cos', '0.5', '800.0000'),
                                                          ('fixed_amount', '300', '300.0000')])
def test_other_charge_types(charge_type, value, expected):
    tiers = [{'min_days': 0, 'max_days': 365, 'charge_type': charge_type, 'value': value}]

    assert str(charge(40, tiers=tiers)['charge']) == expected


def test_the_highest_tier_covers_every_day_beyond_it():
    result = charge(500)

    assert (result['tier']['min_days'], str(result['charge'])) == (120, '200.0000')


def test_no_tier_covers_a_departure_already_past():
    with pytest.raises(ValidationFailedError):
        charge(-1)
