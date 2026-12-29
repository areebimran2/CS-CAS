"""
Pricing snapshots (Req 8): what a booking stores of the price it was sold at, and reading it back.
The line is the spec's worked example cabin, priced by the engine from unsaved rows with 4-place decimals as the
database stores them, so these tests have no database.
"""
import json
import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from catalogs.models import CustomCost
from catalogs.services.fx import Rate
from common.enums import (
    CustomCostAppliesTo,
    CustomCostMode,
    DiscountKind,
    FXMode,
    FXRateSource,
    Occupancy,
    PriceSource,
    SalesChannel,
)
from common.exceptions import CabinUnpricedError, ValidationFailedError
from discounts.models import Discount
from pricing.models import CabinCostCustom, SeasonShipCost
from pricing.services.engine import convert, price_cabin
from pricing.services.snapshots import make_snapshot, read_snapshot

TWO_PAX, B2B, B2C = Occupancy.TWO_PAX, SalesChannel.B2B, SalesChannel.B2C
PRICED_AT = datetime(2025, 10, 1, 9, 30, tzinfo=timezone.utc)
LIVE_RATE = Rate(base='EUR', quote='USD', rate=Decimal('1.08000000'), source=FXRateSource.LIVE,
                 fetched_at=datetime(2025, 10, 1, 6, 0, tzinfo=timezone.utc))


def priced_line(rate=None):
    """
    A line as the loader returns it, with the keys a snapshot reads: base 1,000 EUR, port fees 50 EUR per cabin,
    margins 15%/25%, a 20% discount and floors 5%/10%, shown at `rate` when one is given.
    """
    port_fees = CabinCostCustom(custom_cost=CustomCost(id=uuid.uuid4(), label='Port fees', mode=CustomCostMode.FIXED,
                                                       applies_to=CustomCostAppliesTo.PER_CABIN),
                                value=Decimal('50.0000'), currency='EUR')
    flash_sale = Discount(id=uuid.uuid4(), name='Flash sale', kind=DiscountKind.PERCENT, value=Decimal('0.2000'))
    pricing = price_cabin(
        SeasonShipCost(base_per_pax=Decimal('1000.0000'), currency='EUR', single_multiplier=Decimal('1.5000')),
        [port_fees],
        margins={B2B: Decimal('0.1500'), B2C: Decimal('0.2500')},
        floors={B2B: Decimal('0.0500'), B2C: Decimal('0.1000')},
        discounts={B2B: flash_sale, B2C: flash_sale})
    shown = convert(pricing, rate=rate.rate, currency=rate.quote) if rate else pricing
    return {'sailing_id': uuid.uuid4(), 'cabin_id': uuid.uuid4(), 'source': PriceSource.BULK, 'pricing': pricing,
            'rate': rate, 'shown': shown}


def stored(line, fx_mode=FXMode.MANUAL):
    """The line's 2-pax B2B snapshot after a trip through JSON, as a booking would read it from the database."""
    return json.loads(json.dumps(make_snapshot(line, TWO_PAX, B2B, priced_at=PRICED_AT, fx_mode=fx_mode)))


def exact(value):
    """The value with each decimal as its string, so that equal values also have the same decimal places."""
    if isinstance(value, dict):
        return {key: exact(item) for key, item in value.items()}
    if isinstance(value, list):
        return [exact(item) for item in value]
    return str(value) if isinstance(value, Decimal) else value


def leaves(value):
    """Every value in the snapshot that isn't an object or a list."""
    if isinstance(value, dict):
        for item in value.values():
            yield from leaves(item)
    elif isinstance(value, list):
        for item in value:
            yield from leaves(item)
    else:
        yield value


def test_snapshot_has_no_json_numbers():
    snapshot = stored(priced_line(LIVE_RATE), fx_mode=FXMode.LIVE)

    assert not [leaf for leaf in leaves(snapshot) if isinstance(leaf, (int, float)) and not isinstance(leaf, bool)]
    # Amounts have 4 places; margins and rates keep the places they were stored with.
    assert (snapshot['base_per_pax'], snapshot['final'], snapshot['margin'], snapshot['fx']['rate']) == (
        '1000.0000', '2152.5000', '0.1500', '1.08000000')


def test_snapshot_reads_back_to_the_values_it_was_made_from():
    line = priced_line()
    pricing = line['pricing']
    sale = pricing.sale(TWO_PAX, B2B)
    custom = pricing.custom_costs[0]

    values = read_snapshot(stored(line))

    assert exact(values) == exact({
        'sailing_id': line['sailing_id'], 'cabin_id': line['cabin_id'], 'occupancy': TWO_PAX, 'channel': B2B,
        'source': PriceSource.BULK, 'currency': 'EUR', 'base_per_pax': pricing.base_per_pax,
        'single_multiplier': pricing.single_multiplier,
        'custom_costs': [{'custom_cost_id': custom['custom_cost_id'], 'label': 'Port fees',
                          'mode': CustomCostMode.FIXED, 'applies_to': CustomCostAppliesTo.PER_CABIN,
                          'value': custom['value'], 'currency': 'EUR', 'amount': custom['amounts']['two_pax']}],
        'cos': sale.cos, 'margin': sale.margin, 'rack': sale.rack,
        'discount': {'discount_id': sale.discount.discount_id, 'name': 'Flash sale', 'kind': DiscountKind.PERCENT,
                     'value': sale.discount.value},
        'proposed': sale.proposed, 'floor': sale.floor, 'floor_price': sale.floor_price, 'final': sale.final,
        'floor_applied': True, 'priced_at': PRICED_AT,
        'fx': dict.fromkeys(['mode', 'display_currency', 'rate', 'fetched_at', 'manual_fallback', 'is_stale', 'final']),
    })


def test_snapshot_reads_back_how_the_price_was_shown_in_the_display_currency():
    values = read_snapshot(stored(priced_line(LIVE_RATE), fx_mode=FXMode.LIVE))

    # Amounts stay in the price's own currency; only the fx part's final sale is converted (2,152.5000 × 1.08).
    assert (values['currency'], str(values['final'])) == ('EUR', '2152.5000')
    assert exact(values['fx']) == {'mode': FXMode.LIVE, 'display_currency': 'USD', 'rate': '1.08000000',
                                   'fetched_at': LIVE_RATE.fetched_at, 'manual_fallback': False, 'is_stale': False,
                                   'final': '2324.7000'}


def test_unpriced_line_has_no_snapshot():
    line = {**priced_line(), 'source': None, 'pricing': None, 'shown': None}

    with pytest.raises(CabinUnpricedError):
        make_snapshot(line, TWO_PAX, B2B, priced_at=PRICED_AT, fx_mode=FXMode.MANUAL)


def test_json_number_in_place_of_a_decimal_is_rejected_naming_its_path():
    snapshot = stored(priced_line())
    snapshot['custom_costs'][0]['amount'] = 50.0

    with pytest.raises(ValidationFailedError) as error:
        read_snapshot(snapshot)

    assert [e['field'] for e in error.value.errors] == ['custom_costs[0].amount']
