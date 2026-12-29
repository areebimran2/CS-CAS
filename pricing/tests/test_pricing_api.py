"""
Tests for the pricing views (spec G1, G5): the pricing lines (`GET /api/pricing`), the totals
(`GET /api/pricing/totals`) and the graph (`GET /api/pricing/graph`), and how they agree with the cabin drill-down,
the loader and the booking snapshot.
"""
import uuid
from datetime import date, timedelta

import pytest
from django.utils import timezone

from catalogs.models import ExchangeRatesManual
from common.enums import DiscountKind, DiscountTargetKind, FXMode, Occupancy, SalesChannel
from common.testing import ApiClient
from discounts.models import Discount, DiscountTarget
from myauth.models import UserPreference
from pricing.services import costs, engine, snapshots
from seasons_sailings.models import Sailing, Season
from ships_cabins.models import Cabin

LINES, TOTALS, GRAPH = '/api/pricing', '/api/pricing/totals', '/api/pricing/graph'
URLS = [LINES, TOTALS, GRAPH]
NO_FX = {'mode': 'manual', 'display_currency': None, 'rates': [], 'rates_fetched_at': None, 'is_stale': False}


def query(season, ship, sailings=(), **params):
    """The query of a scope: the season, the ship and the chosen sailings (every sailing when none), plus `params`."""
    return {'season_id': str(season.id), 'ship_id': str(ship.id), 'sailing_id': [str(s.id) for s in sailings],
            **{name: value for name, value in params.items() if value is not None}}


def drill_down(client, sailing, cabin, **params):
    """The cabin's drill-down on the sailing."""
    params = {name: value for name, value in params.items() if value is not None}
    response = client.get(f'/api/pricing/sailings/{sailing.id}/cabins/{cabin.id}', params)
    assert response.status_code == 200, response.json()
    return response.json()


def make_cabin(ship, number, category):
    return Cabin.objects.create(ship=ship, number=number, name=f'Cabin {number}', category=category)


def discount_on(cabin):
    """A 20% discount for both channels, in force now, on the cabin, with the default floors (B2B 5%, B2C 10%)."""
    now = timezone.now()
    discount = Discount.objects.create(name='Flash sale', kind=DiscountKind.PERCENT, value='0.20',
                                       starts_at=now - timedelta(days=1), ends_at=now + timedelta(days=1))
    DiscountTarget.objects.create(discount=discount, target_kind=DiscountTargetKind.CABIN, cabin=cabin)
    return discount


def eur(amount):
    return {'amount': amount, 'currency': 'EUR'}


@pytest.fixture
def with_port_fees(set_bulk_price, port_fees):
    """Bulk-price the ship's cabins on the sailings at EUR 1,000 per passenger plus EUR 50 port fees per cabin."""
    def price(sailings, target=None):
        return set_bulk_price(sailings, target, custom_costs=[{'custom_cost_id': str(port_fees.id), 'value': '50'}])
    return price


# -- Lines

def test_one_line_per_sailing_and_cabin_archived_included(superuser_client, season, ship, sailing, next_sailing,
                                                          cabin_401, cabin_402, cabin_501):
    Sailing.objects.filter(id=next_sailing.id).update(is_archived=True)
    Cabin.objects.filter(id=cabin_402.id).update(is_archived=True)

    page = superuser_client.get(LINES, query(season, ship)).json()

    assert page['count'] == 6
    assert [(line['sailing_id'], line['cabin']['number'], line['status']) for line in page['items']] == [
        (str(sailing.id), '401', 'unpriced'), (str(sailing.id), '402', 'archived'),
        (str(sailing.id), '501', 'unpriced'), (str(next_sailing.id), '401', 'archived'),
        (str(next_sailing.id), '402', 'archived'), (str(next_sailing.id), '501', 'archived')]


def test_a_repeated_sailing_id_gives_its_lines_once(superuser_client, season, ship, sailing, next_sailing, cabin_401,
                                                    cabin_402):
    page = superuser_client.get(LINES, query(season, ship, [sailing, sailing])).json()

    assert page['count'] == 2
    assert {line['sailing_id'] for line in page['items']} == {str(sailing.id)}


def test_no_sailings_gives_an_empty_page(superuser_client, season, ship, cabin_401):
    assert superuser_client.get(LINES, query(season, ship)).json() == {'count': 0, 'items': []}


# -- Order and pages

def test_lines_by_departure_then_natural_cabin_order(superuser_client, season, ship, sailing, premium):
    make_cabin(ship, '10', premium)
    make_cabin(ship, '2', premium)
    earlier = Sailing.objects.create(season=season, ship=ship, departure_date=date(2025, 9, 20), nights=7)

    lines = superuser_client.get(LINES, query(season, ship)).json()['items']

    assert [(line['sailing_id'], line['cabin']['number']) for line in lines] == [
        (str(earlier.id), '2'), (str(earlier.id), '10'), (str(sailing.id), '2'), (str(sailing.id), '10')]


@pytest.mark.parametrize('limit, offset', [(1, 0), (2, 2), (4, 4)])
def test_pages_by_limit_and_offset(superuser_client, season, ship, sailing, next_sailing, cabin_401, cabin_402,
                                   cabin_501, limit, offset):
    every_line = superuser_client.get(LINES, query(season, ship)).json()['items']

    page = superuser_client.get(LINES, query(season, ship, limit=limit, offset=offset)).json()

    assert page == {'count': 6, 'items': every_line[offset:offset + limit]}


# -- Shapes and errors

def test_unpriced_line_and_cell_shapes(superuser_client, season, ship, sailing, cabin_401):
    line = superuser_client.get(LINES, query(season, ship)).json()['items'][0]
    cell = superuser_client.get(GRAPH, query(season, ship)).json()['cells'][0]

    assert line.pop('cabin')['id'] == str(cabin_401.id)
    assert line == {'sailing_id': str(sailing.id), 'status': 'unpriced', 'source': None, 'currency': None,
                    'base_per_pax': None, 'single_multiplier': None, 'custom_costs': [], 'cos': None, 'b2b': None,
                    'b2c': None, 'fx': NO_FX}
    assert cell == {'sailing_id': str(sailing.id), 'cabin_id': str(cabin_401.id),
                    'category_id': str(cabin_401.category_id), 'deck': 'Main', 'status': 'unpriced',
                    'currency': None, 'final_b2b': None, 'final_b2c': None}


@pytest.mark.parametrize('url', URLS)
@pytest.mark.parametrize('unknown', ['season_id', 'ship_id'])
def test_unknown_season_or_ship_is_404_before_sailings_are_checked(superuser_client, season, ship, url, unknown):
    params = {**query(season, ship), 'sailing_id': [str(uuid.uuid4())], unknown: str(uuid.uuid4())}

    response = superuser_client.get(url, params)

    assert (response.status_code, response.json()['type']) == (404, 'NOT_FOUND')


@pytest.mark.parametrize('url', URLS)
def test_a_sailing_outside_the_scope_is_422(superuser_client, season, ship, sailing, url):
    later_season = Season.objects.create(name='2026/27', start_date=date(2026, 9, 1), end_date=date(2027, 8, 31),
                                         default_margin_b2b='0.15', default_margin_b2c='0.25')
    foreign = Sailing.objects.create(season=later_season, ship=ship, departure_date=date(2026, 10, 1), nights=7)
    missing = uuid.uuid4()

    response = superuser_client.get(url, {**query(season, ship),
                                          'sailing_id': [str(sailing.id), str(foreign.id), str(missing)]})

    assert (response.status_code, response.json()['type']) == (422, 'VALIDATION_FAILED')
    errors = response.json()['errors']
    assert [error['field'] for error in errors] == ['sailing_id', 'sailing_id']
    assert {error['message'].split()[0] for error in errors} == {str(foreign.id), str(missing)}


INVALID = [('season_id', 'x'), ('season_id', None), ('ship_id', 'x'), ('occupancy', '3-pax'), ('fx_mode', 'cheap'),
           ('display_currency', 'EURO')]


@pytest.mark.parametrize('url, field, value', [(url, field, value) for url in URLS for field, value in INVALID
                                               if (url, field) != (TOTALS, 'occupancy')])  # totals cover both
def test_an_invalid_parameter_is_422_naming_it(superuser_client, season, ship, url, field, value):
    params = {**query(season, ship), field: value}
    if value is None:
        del params[field]

    response = superuser_client.get(url, params)

    assert (response.status_code, response.json()['type']) == (422, 'VALIDATION_FAILED')
    assert [error['loc'][-1] for error in response.json()['errors']] == [field]


@pytest.mark.parametrize('url', URLS)
def test_without_pricing_view_is_403(make_user, season, ship, url):
    response = ApiClient(make_user(permissions=['ships.view'])).get(url, query(season, ship))

    assert (response.status_code, response.json()['type']) == (403, 'PERMISSION_DENIED')


# -- FX

@pytest.mark.parametrize('url', URLS)
def test_the_users_fx_mode_is_used_when_omitted_and_left_unchanged(make_user, season, ship, sailing, cabin_401, url):
    user = make_user(permissions=['pricing.view'])
    UserPreference.objects.filter(user=user).update(fx_mode=FXMode.LIVE)  # the row is made with the user
    client = ApiClient(user)

    def fx_mode(**params):
        body = client.get(url, query(season, ship, **params)).json()
        return (body['items'][0] if url == LINES else body)['fx']['mode']

    assert (fx_mode(), fx_mode(fx_mode='manual')) == ('live', 'manual')
    assert UserPreference.objects.get(user=user).fx_mode == FXMode.LIVE


def test_a_converted_line_lists_its_rate(superuser_client, with_port_fees, season, ship, sailing, cabin_401):
    ExchangeRatesManual.objects.create(base='EUR', quote='GBP', rate='0.85')
    with_port_fees([sailing])

    line = superuser_client.get(LINES, query(season, ship, display_currency='GBP')).json()['items'][0]

    assert (line['currency'], line['base_per_pax'], line['cos'], line['b2b']['final']) == (
        'GBP', '850.0000', '1742.5000', '2003.8750')
    assert line['custom_costs'][0]['amount'] == '42.5000'
    assert line['fx'] == {'mode': 'manual', 'display_currency': 'GBP', 'rates': [
        {'base': 'EUR', 'quote': 'GBP', 'rate': '0.85000000', 'source': 'manual', 'inverse': False,
         'fetched_at': None, 'is_stale': False, 'manual_fallback': False}], 'rates_fetched_at': None, 'is_stale': False}


@pytest.mark.parametrize('url', URLS)
def test_a_missing_rate_is_409_with_no_amounts(superuser_client, set_bulk_price, season, ship, sailing, cabin_401,
                                               url):
    set_bulk_price([sailing])

    response = superuser_client.get(url, query(season, ship, display_currency='USD'))

    body = response.json()
    assert (response.status_code, body['type']) == (409, 'FX_RATE_MISSING')
    assert [error['message'] for error in body['errors']] == ['No EUR→USD rate']
    assert not {'items', 'cells', 'totals'} & body.keys()


def test_amounts_are_strings_with_4_places(superuser_client, with_port_fees, season, ship, sailing, cabin_401,
                                           port_fees):
    with_port_fees([sailing])

    line = superuser_client.get(LINES, query(season, ship)).json()['items'][0]
    single = superuser_client.get(LINES, query(season, ship, occupancy='single')).json()['items'][0]

    assert (line['status'], line['source'], line['currency'], line['fx']) == ('priced', 'bulk', 'EUR', NO_FX)
    assert (line['base_per_pax'], line['single_multiplier'], line['cos']) == ('1000.0000', '1.5000', '2050.0000')
    assert line['custom_costs'] == [{'custom_cost_id': str(port_fees.id), 'label': 'Port fees', 'amount': '50.0000'}]
    assert line['b2b'] == {'margin': '0.1500', 'rack': '2357.5000', 'discount': None, 'floor_applied': False,
                           'final': '2357.5000'}
    assert (single['cos'], single['b2c']['final']) == ('1550.0000', '1937.5000')


# -- Totals

def test_totals_cover_both_occupancies(superuser_client, with_port_fees, season, ship, sailing, cabin_401):
    with_port_fees([sailing])

    totals = superuser_client.get(TOTALS, query(season, ship)).json()['totals']

    assert totals == {
        'two_pax': {'cos': [eur('2050.0000')], 'sales_b2b': [eur('2357.5000')], 'sales_b2c': [eur('2562.5000')]},
        'single': {'cos': [eur('1550.0000')], 'sales_b2b': [eur('1782.5000')], 'sales_b2c': [eur('1937.5000')]}}


def test_unpriced_and_archived_lines_count_in_coverage_only(superuser_client, set_bulk_price, season, ship, sailing,
                                                            premium, cabin_401, cabin_402, cabin_501):
    set_bulk_price([sailing], {'category_id': str(premium.id)})  # 401 and 402; 501 is a Suite
    Cabin.objects.filter(id=cabin_402.id).update(is_archived=True)

    body = superuser_client.get(TOTALS, query(season, ship)).json()

    assert body['totals']['two_pax']['cos'] == [eur('2000.0000')]
    assert body['coverage'] == {'cabins_total': 3, 'priced': 1, 'unpriced': 1, 'review': 0, 'overridden': 0,
                                'archived': 1}


def test_totals_per_currency_in_code_order(superuser_client, set_bulk_price, season, ship, sailing, cabin_401,
                                           cabin_402, cabin_501):
    set_bulk_price([sailing])
    superuser_client.put(f'/api/pricing/sailings/{sailing.id}/cabins/{cabin_401.id}',
                         {'base_per_pax': '800', 'currency': 'GBP'})  # the first line is in GBP

    body = superuser_client.get(TOTALS, query(season, ship)).json()

    assert body['totals']['two_pax']['cos'] == [eur('4000.0000'), {'amount': '1600.0000', 'currency': 'GBP'}]
    assert (body['coverage']['priced'], body['coverage']['overridden']) == (2, 1)


@pytest.mark.parametrize('display_currency, expected', [(None, []), ('GBP', [{'amount': '0.0000', 'currency': 'GBP'}])])
def test_totals_when_nothing_counts(superuser_client, season, ship, sailing, cabin_401, display_currency, expected):
    totals = superuser_client.get(TOTALS, query(season, ship, display_currency=display_currency)).json()['totals']

    assert [amounts for occupancy in totals.values() for amounts in occupancy.values()] == [expected] * 6


def test_graph_coverage_equals_totals_coverage(superuser_client, set_bulk_price, season, ship, sailing, next_sailing,
                                               premium, cabin_401, cabin_402, cabin_501):
    set_bulk_price([sailing], {'category_id': str(premium.id)})
    Cabin.objects.filter(id=cabin_402.id).update(is_archived=True)

    graph = superuser_client.get(GRAPH, query(season, ship)).json()
    totals = superuser_client.get(TOTALS, query(season, ship)).json()

    assert graph['coverage'] == totals['coverage']
    assert graph['coverage']['cabins_total'] == len(graph['cells']) == 6


# -- Consistency

@pytest.mark.parametrize('display_currency, cos, finals', [
    (None, '2050.0000', ('2152.5000', '2255.0000')),
    ('GBP', '1742.5000', ('1829.6250', '1916.7500')),  # each EUR amount × 0.85
])
def test_every_view_agrees_on_cos_and_final(superuser_client, with_port_fees, season, ship, sailing, cabin_401,
                                            display_currency, cos, finals):
    """Cabin 401, 2-pax, with a 20% discount: the views, the loader's totals and the snapshot give the same prices."""
    ExchangeRatesManual.objects.create(base='EUR', quote='GBP', rate='0.85')
    with_port_fees([sailing])
    discount_on(cabin_401)
    params = query(season, ship, [sailing], display_currency=display_currency)

    sales = {sale['channel']: sale for sale in drill_down(superuser_client, sailing, cabin_401,
                                                          display_currency=display_currency)['sales']
             if sale['occupancy'] == Occupancy.TWO_PAX}
    line = superuser_client.get(LINES, params).json()['items'][0]
    cell = superuser_client.get(GRAPH, params).json()['cells'][0]
    totals = superuser_client.get(TOTALS, params).json()['totals']['two_pax']
    moment = timezone.now()
    loaded = costs.price_cabins(ship, [sailing], [cabin_401], moment=moment, fx_mode=FXMode.MANUAL,
                                display_currency=display_currency)['lines']
    computed = engine.price_totals(loaded, display_currency)['two_pax']
    priced = costs.price_cabin(sailing, cabin_401, moment=moment, fx_mode=FXMode.MANUAL,
                               display_currency=display_currency)
    snapshot = {channel: snapshots.make_snapshot(priced, Occupancy.TWO_PAX, channel, priced_at=moment,
                                                 fx_mode=FXMode.MANUAL)
                for channel in [SalesChannel.B2B, SalesChannel.B2C]}

    def snapshot_final(channel):  # a snapshot keeps its own currency, and records the converted final under `fx`
        return snapshot[channel]['fx']['final'] if display_currency else snapshot[channel]['final']

    costs_of_sale = {
        'drill-down': sales['b2b']['cos'],
        'line': line['cos'],
        'totals': totals['cos'][0]['amount'],
        'price_totals': format(computed['cos'][0]['amount'], 'f'),
        **({} if display_currency else {'snapshot': snapshot[SalesChannel.B2B]['cos']}),
    }
    final_sales = {
        'drill-down': (sales['b2b']['final'], sales['b2c']['final']),
        'line': (line['b2b']['final'], line['b2c']['final']),
        'cell': (cell['final_b2b'], cell['final_b2c']),
        'totals': (totals['sales_b2b'][0]['amount'], totals['sales_b2c'][0]['amount']),
        'price_totals': (format(computed['sales_b2b'][0]['amount'], 'f'),
                         format(computed['sales_b2c'][0]['amount'], 'f')),
        'snapshot': (snapshot_final(SalesChannel.B2B), snapshot_final(SalesChannel.B2C)),
    }
    assert costs_of_sale == dict.fromkeys(costs_of_sale, cos)
    assert final_sales == dict.fromkeys(final_sales, finals)


# -- Worked example and margins

def test_worked_example_through_the_drill_down(superuser_client, with_port_fees, sailing, cabin_401):
    """spec.html §6: base EUR 1,000, port fees EUR 50 per cabin, margins 15%/25%, a 20% discount, floors 5%/10%."""
    with_port_fees([sailing])
    discount = discount_on(cabin_401)

    sales = drill_down(superuser_client, sailing, cabin_401)['sales']

    assert [(s['occupancy'], s['channel'], s['cos'], s['rack'], s['proposed'], s['floor_price'], s['final'],
             s['floor_applied']) for s in sales] == [
        ('2-pax', 'b2b', '2050.0000', '2357.5000', '1886.0000', '2152.5000', '2152.5000', True),
        ('2-pax', 'b2c', '2050.0000', '2562.5000', '2050.0000', '2255.0000', '2255.0000', True),
        ('single', 'b2b', '1550.0000', '1782.5000', '1426.0000', '1627.5000', '1627.5000', True),
        ('single', 'b2c', '1550.0000', '1937.5000', '1550.0000', '1705.0000', '1705.0000', True)]
    assert {s['discount']['discount_id'] for s in sales} == {str(discount.id)}


def test_an_overridden_cabin_uses_the_sailings_margins(superuser_client, season, ship, sailing, cabin_401):
    superuser_client.put(f'/api/pricing/sailings/{sailing.id}/margins', {'margin_b2b': '0.10', 'margin_b2c': '0.20'})
    superuser_client.put(f'/api/pricing/sailings/{sailing.id}/cabins/{cabin_401.id}',
                         {'base_per_pax': '1000', 'currency': 'EUR'})

    pricing = drill_down(superuser_client, sailing, cabin_401)
    line = superuser_client.get(LINES, query(season, ship)).json()['items'][0]

    assert pricing['status'] == 'overridden'
    assert pricing['margins'] == {'sailing_id': str(sailing.id), 'margin_b2b': '0.1000', 'margin_b2c': '0.2000',
                                  'overridden': True}
    assert [(s['margin'], s['rack']) for s in pricing['sales'][:2]] == [('0.1000', '2200.0000'),
                                                                         ('0.2000', '2400.0000')]
    assert (line['b2b']['margin'], line['b2c']['margin']) == ('0.1000', '0.2000')
