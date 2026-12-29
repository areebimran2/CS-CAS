"""
The pricing engine's steps 4 to 7 (spec section 6): margin → rack price, discount → proposed sale, floor → final sale,
and conversion to a display currency.
The spec's worked example: base EUR 1,000, multiplier 1.50, port fees EUR 50 per cabin, margins B2B 15% and B2C 25%,
a 20% discount on both channels, floors B2B 5% and B2C 10%. These tests have no database: rows are unsaved.
"""
import copy
import uuid
from decimal import Decimal

import pytest

from catalogs.models import CustomCost
from common.enums import DiscountKind, Occupancy, SalesChannel
from common.exceptions import ValidationFailedError
from discounts.models import Discount
from pricing.models import DEFAULT_FLOORS, CabinCostCustom, SeasonShipCost
from pricing.services.engine import convert, price_cabin, round_amount, round_display

TWO_PAX, SINGLE = Occupancy.TWO_PAX, Occupancy.SINGLE
B2B, B2C = SalesChannel.B2B, SalesChannel.B2C


def price(base='1000', multiplier='1.50'):
    return SeasonShipCost(base_per_pax=Decimal(base), currency='EUR', single_multiplier=Decimal(multiplier))


def port_fees():
    return CabinCostCustom(custom_cost=CustomCost(mode='fixed', applies_to='per_cabin'), value=Decimal('50'),
                           currency='EUR')


def discount(kind=DiscountKind.PERCENT, value='0.20'):
    return Discount(id=uuid.uuid4(), name='Flash sale', kind=kind, value=Decimal(value))


def by_channel(b2b, b2c):
    return {B2B: Decimal(b2b), B2C: Decimal(b2c)}


def priced(row=None, *, margins=('0.15', '0.25'), floors=DEFAULT_FLOORS, discounts=(None, None)):
    """The engine's price for the worked example's cabin, with whatever the test changes."""
    return price_cabin(row or price(), [port_fees()], margins=by_channel(*margins), floors=floors,
                       discounts={B2B: discounts[0], B2C: discounts[1]})


@pytest.mark.parametrize('occupancy, channel, cos, rack, proposed, floor_price, final', [
    (TWO_PAX, B2B, '2050.0000', '2357.5000', '1886.0000', '2152.5000', '2152.5000'),
    (TWO_PAX, B2C, '2050.0000', '2562.5000', '2050.0000', '2255.0000', '2255.0000'),
    (SINGLE, B2B, '1550.0000', '1782.5000', '1426.0000', '1627.5000', '1627.5000'),
    (SINGLE, B2C, '1550.0000', '1937.5000', '1550.0000', '1705.0000', '1705.0000'),
])
def test_spec_worked_example(occupancy, channel, cos, rack, proposed, floor_price, final):
    flash_sale = discount()
    result = priced(floors=by_channel('0.05', '0.10'), discounts=(flash_sale, flash_sale))

    sale = result.sale(occupancy, channel)

    # Compared as strings, so each amount also has exactly 4 decimal places.
    assert [str(sale.cos), str(sale.rack), str(sale.proposed), str(sale.floor_price), str(sale.final)] == [
        cos, rack, proposed, floor_price, final]
    assert sale.floor_applied


def test_no_price_gives_no_sale_prices():
    assert price_cabin(None, [], margins=by_channel('0.15', '0.25'), floors=DEFAULT_FLOORS,
                       discounts={B2B: None, B2C: None}) is None


def test_margin_below_the_default_floor_is_raised_to_it():
    # Req 5.4: CoS 2,050.0000 at a 3% margin gives a rack price under the default 5% B2B floor.
    sale = priced(margins=('0.03', '0.25')).sale(TWO_PAX, B2B)

    assert (str(sale.cos), str(sale.rack), str(sale.final)) == ('2050.0000', '2111.5000', '2152.5000')
    assert sale.floor_applied


def test_fixed_discount_above_the_rack_price_gives_a_proposed_sale_of_zero():
    sale = priced(discounts=(discount(DiscountKind.FIXED, '5000'), None)).sale(TWO_PAX, B2B)

    assert sale.proposed == 0
    assert sale.final == sale.floor_price


@pytest.mark.parametrize('amount, rounded', [('1.00005', '1.0001'), ('2.00004', '2.0000'), ('-1.00005', '-1.0001')])
def test_round4_rounds_ties_away_from_zero(amount, rounded):
    assert str(round_amount(Decimal(amount))) == rounded


@pytest.mark.parametrize('amount, shown', [
    ('2.345', '2.35'), ('1.005', '1.01'), ('-2.345', '-2.35'), ('1886', '1886.00'),
])
def test_round2_rounds_ties_away_from_zero_to_two_places(amount, shown):
    assert str(round_display(Decimal(amount))) == shown


@pytest.mark.parametrize('field, changes', [
    ('base_per_pax', {'row': price(base='-1')}),
    ('single_multiplier', {'row': price(multiplier='0.99')}),
    ('margin_b2c', {'margins': ('0.15', '-0.01')}),
    ('floor_b2b', {'floors': by_channel('-0.01', '0.10')}),
    ('discount_b2b.value', {'discounts': (discount(DiscountKind.PERCENT, '1.01'), None)}),
    ('discount_b2c.value', {'discounts': (None, discount(DiscountKind.FIXED, '-1'))}),
])
def test_invalid_input_is_rejected_by_name(field, changes):
    with pytest.raises(ValidationFailedError) as error:
        priced(**changes)

    assert [e['field'] for e in error.value.errors] == [field]


def test_converted_amount_is_the_amount_times_the_rate():
    # Req 2.2: the worked example's 2-pax B2B proposed sale, 1,886.0000 EUR, at a rate of 1.08.
    flash_sale = discount()
    converted = convert(priced(discounts=(flash_sale, flash_sale)), rate=Decimal('1.08'), currency='USD')

    assert converted.currency == 'USD'
    assert str(converted.sale(TWO_PAX, B2B).proposed) == '2036.8800'


def test_a_fixed_discount_value_is_converted_and_a_percent_one_is_not():
    result = priced(discounts=(discount(DiscountKind.FIXED, '100'), discount()))

    converted = convert(result, rate=Decimal('1.08'), currency='USD')

    assert str(converted.sale(TWO_PAX, B2B).discount.value) == '108.0000'
    assert converted.sale(TWO_PAX, B2C).discount.value == Decimal('0.20')


def test_converting_leaves_the_original_price_unchanged():
    result = priced(discounts=(discount(DiscountKind.FIXED, '100'), discount()))
    before = copy.deepcopy(result)

    converted = convert(result, rate=Decimal('1.08'), currency='USD')

    assert converted != result
    assert result == before
