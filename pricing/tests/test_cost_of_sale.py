"""
The cost of sale (spec section 6): base × occupancy + custom costs, where the occupancy is 2 for two passengers or the
single multiplier. The spec's worked example: base EUR 1,000, multiplier 1.50, port fees EUR 50 per cabin.
"""
from decimal import Decimal

import pytest

from catalogs.models import CustomCost
from common.enums import Occupancy
from pricing.models import CabinCostCustom, SeasonShipCost
from pricing.services.engine import cost_of_sale

TWO_PAX, SINGLE = Occupancy.TWO_PAX, Occupancy.SINGLE


def price(base='1000', multiplier='1.50'):
    return SeasonShipCost(base_per_pax=Decimal(base), currency='EUR', single_multiplier=Decimal(multiplier))


def fixed(value, applies_to='per_cabin'):
    return CabinCostCustom(custom_cost=CustomCost(mode='fixed', applies_to=applies_to), value=Decimal(value),
                           currency='EUR')


def percent(fraction):
    return CabinCostCustom(custom_cost=CustomCost(mode='percent', applies_to='per_cabin'), percent=Decimal(fraction))


def test_spec_worked_example():
    port_fees = [fixed('50')]

    assert cost_of_sale(price(), port_fees, TWO_PAX) == Decimal('2050')
    assert cost_of_sale(price(), port_fees, SINGLE) == Decimal('1550')


@pytest.mark.parametrize('custom_cost, two_pax, single', [
    (fixed('50', applies_to='per_cabin'), '2050', '1550'),  # once per cabin
    (fixed('50', applies_to='per_pax'), '2100', '1550'),  # once per passenger
    (percent('0.10'), '2200', '1650'),  # 10% of the base the passengers pay: 2,000 or 1,500
])
def test_each_kind_of_custom_cost(custom_cost, two_pax, single):
    assert cost_of_sale(price(), [custom_cost], TWO_PAX) == Decimal(two_pax)
    assert cost_of_sale(price(), [custom_cost], SINGLE) == Decimal(single)


def test_rounds_half_up_to_four_decimal_places():
    # 100.0002 × 1.25 = 125.00025, which rounds half up to 125.0003 (rounding to even would give 125.0002).
    assert cost_of_sale(price(base='100.0002', multiplier='1.25'), [], SINGLE) == Decimal('125.0003')
