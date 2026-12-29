"""
The cost of the pricing views (Requirement 13). Each view loads its whole scope in a fixed number of queries, so a
large scope makes no more queries than a scope of one sailing with one cabin.

Both scopes being compared have at least one discount in force. The discounts' targets are read by a prefetch query
that Django skips when no discount is in force, so a scope without one makes one query fewer; that difference comes
from there being no discounts, not from the scope's size. Likewise the rate lookup is skipped when no price needs
converting, so both scopes are shown in USD with manual rates, from prices in other currencies.
"""
import time
from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from catalogs.models import CabinCategory, CustomCost, ExchangeRatesManual
from common.enums import DiscountTargetKind
from discounts.models import Discount, DiscountTarget
from pricing.models import CabinCost, CabinCostCustom, CabinCostOverride, SailingMargin, SeasonShipCost, ShipCustomCost
from seasons_sailings.models import Sailing
from ships_cabins.models import Cabin, Ship, ShipCurrency

FX = 'fx_mode=manual&display_currency=USD'


# -- Helpers

def count_queries(client, url) -> int:
    """The number of queries a successful GET of `url` makes."""
    with CaptureQueriesContext(connection) as context:
        response = client.get(url)
    assert response.status_code == 200, response.json()
    return len(context.captured_queries)


def scope_query(season, ship) -> str:
    return f'season_id={season.id}&ship_id={ship.id}&{FX}'


def make_custom_costs(count, key='cost') -> list:
    return [CustomCost.objects.create(key=f'{key}_{n}', label=f'{key} {n}', mode='fixed', applies_to='per_cabin')
            for n in range(count)]


def bulk_price(season, ship, sailings, cabins, *, custom_costs, **fields) -> SeasonShipCost:
    """A EUR 1,000 bulk set pricing each cabin on each sailing, with EUR 50 for each custom cost."""
    bulk_set = SeasonShipCost.objects.create(**{'season': season, 'ship': ship, 'base_per_pax': '1000',
                                                'currency': 'EUR', **fields})
    pairs = [(sailing, cabin) for sailing in sailings for cabin in cabins]
    CabinCost.objects.bulk_create([CabinCost(sailing=s, cabin=c, season_ship_cost=bulk_set) for s, c in pairs])
    CabinCostCustom.objects.bulk_create([CabinCostCustom(sailing=s, cabin=c, custom_cost=cost, value='50')
                                         for s, c in pairs for cost in custom_costs])
    ShipCustomCost.objects.bulk_create([ShipCustomCost(ship=ship, custom_cost=cost) for cost in custom_costs],
                                       ignore_conflicts=True)
    return bulk_set


def make_discount(*, sailings=(), categories=(), cabins=(), **fields) -> Discount:
    """A 10% discount for both channels in force now, with a target for each sailing, category and cabin."""
    now = timezone.now()
    discount = Discount.objects.create(**{'name': 'Offer', 'kind': 'percent', 'value': '0.10',
                                          'starts_at': now - timedelta(days=1), 'ends_at': now + timedelta(days=30),
                                          **fields})
    DiscountTarget.objects.bulk_create(
        [DiscountTarget(discount=discount, target_kind=DiscountTargetKind.SAILING, sailing=s) for s in sailings]
        + [DiscountTarget(discount=discount, target_kind=DiscountTargetKind.CATEGORY, category=c) for c in categories]
        + [DiscountTarget(discount=discount, target_kind=DiscountTargetKind.CABIN, cabin=c) for c in cabins])
    return discount


@pytest.fixture
def usd_rates(db):
    ExchangeRatesManual.objects.bulk_create([ExchangeRatesManual(base='EUR', quote='USD', rate='1.10'),
                                             ExchangeRatesManual(base='GBP', quote='USD', rate='1.30')])


@pytest.fixture
def small_scope(season, ship, sailing, cabin_401, usd_rates):
    """Ship A's one sailing with one cabin, bulk priced in EUR with one custom cost and one discount."""
    bulk_price(season, ship, [sailing], [cabin_401], custom_costs=make_custom_costs(1, key='small'))
    make_discount(cabins=[cabin_401])
    return scope_query(season, ship)


@pytest.fixture
def large_scope(season, premium, usd_rates):
    """
    Ship B's three sailings with five cabins, priced by two bulk sets in EUR and overrides in GBP, with three custom
    costs per cabin, one sailing's own margins, and two discounts with several targets.
    """
    ship = Ship.objects.create(name='Ship B')
    ShipCurrency.objects.bulk_create([ShipCurrency(ship=ship, currency=currency) for currency in ['EUR', 'GBP']])
    season.ships.add(ship)
    sailings = [Sailing.objects.create(season=season, ship=ship, departure_date=season.start_date + timedelta(days=d),
                                       nights=7) for d in (30, 37, 44)]
    suite = CabinCategory.objects.get(name='Suite')
    cabins = [Cabin.objects.create(ship=ship, number=str(number), name=f'Cabin {number}', deck=deck, category=category)
              for number, deck, category in [(101, 'Main', premium), (102, 'Main', premium), (103, 'Lower', premium),
                                             (201, 'Main', suite), (202, 'Lower', suite)]]

    custom_costs = make_custom_costs(3, key='large')
    bulk_price(season, ship, sailings, cabins[:3], custom_costs=custom_costs, category=premium)
    bulk_price(season, ship, sailings, cabins[3:], custom_costs=custom_costs, category=suite, base_per_pax='2000')
    CabinCostOverride.objects.bulk_create([CabinCostOverride(sailing=sailing, cabin=cabin, base_per_pax='900',
                                                             currency='GBP')
                                           for sailing in sailings[:2] for cabin in (cabins[0], cabins[3])])
    SailingMargin.objects.create(sailing=sailings[1], margin_b2b='0.20', margin_b2c='0.30')
    make_discount(sailings=sailings[:2], categories=[premium, suite])
    make_discount(cabins=cabins[1:4], channel='b2b', value='0.05')
    return scope_query(season, ship)


# -- Query counts (Req 13.1, 13.2, 13.3)

@pytest.mark.parametrize('path, paging', [
    ('/api/pricing', '&limit=1&offset=0'),
    ('/api/pricing', '&limit=100&offset=0'),
    ('/api/pricing', '&limit=1&offset=1'),
    ('/api/pricing/totals', ''),
    ('/api/pricing/graph', ''),
])
def test_views_make_no_more_queries_for_a_larger_scope(superuser_client, small_scope, large_scope, path, paging):
    small = count_queries(superuser_client, f'{path}?{small_scope}{paging}')
    large = count_queries(superuser_client, f'{path}?{large_scope}{paging}')
    assert large <= small


def test_list_queries_dont_depend_on_page_size_or_number(superuser_client, large_scope):
    counts = {paging: count_queries(superuser_client, f'/api/pricing?{large_scope}&{paging}')
              for paging in ['limit=1&offset=0', 'limit=100&offset=0', 'limit=1&offset=1']}
    assert len(set(counts.values())) == 1, counts


def test_drill_down_queries_dont_grow_with_custom_costs_or_discounts(superuser_client, season, ship, sailing,
                                                                    cabin_401, cabin_501, usd_rates):
    suite = cabin_501.category
    bulk_price(season, ship, [sailing], [cabin_401], custom_costs=make_custom_costs(1))
    bulk_price(season, ship, [sailing], [cabin_501], custom_costs=make_custom_costs(5, key='extra'))
    make_discount(cabins=[cabin_401])
    make_discount(cabins=[cabin_501])
    make_discount(categories=[suite], channel='b2b')
    make_discount(sailings=[sailing], categories=[suite], value='0.05')

    small = count_queries(superuser_client, f'/api/pricing/sailings/{sailing.id}/cabins/{cabin_401.id}?{FX}')
    large = count_queries(superuser_client, f'/api/pricing/sailings/{sailing.id}/cabins/{cabin_501.id}?{FX}')
    assert large <= small


# -- Response time (Req 13.4)

@pytest.fixture
def scope_of_2000_lines(season, premium, usd_rates):
    """
    Ship C's 20 sailings with 100 cabins, each with one custom cost: every cabin is bulk priced in EUR, and on every
    sailing cabins 1-20 are overridden in GBP. One discount covering every sailing is in force.
    """
    ship = Ship.objects.create(name='Ship C')
    ShipCurrency.objects.bulk_create([ShipCurrency(ship=ship, currency=currency) for currency in ['EUR', 'GBP']])
    season.ships.add(ship)
    sailings = Sailing.objects.bulk_create([
        Sailing(season=season, ship=ship, departure_date=season.start_date + timedelta(days=7 * n), nights=7)
        for n in range(20)])
    cabins = Cabin.objects.bulk_create([Cabin(ship=ship, number=str(n), name=f'Cabin {n}', category=premium)
                                        for n in range(1, 101)])

    bulk_price(season, ship, sailings, cabins, custom_costs=make_custom_costs(1, key='perf'))
    CabinCostOverride.objects.bulk_create([CabinCostOverride(sailing=sailing, cabin=cabin, base_per_pax='900',
                                                             currency='GBP')
                                           for sailing in sailings for cabin in cabins[:20]])
    make_discount(sailings=sailings)
    return scope_query(season, ship)


@pytest.mark.parametrize('path, paging', [
    ('/api/pricing/totals', ''),
    ('/api/pricing/graph', ''),
    ('/api/pricing', '&limit=100&offset=0'),
])
def test_views_respond_within_2_seconds_for_2000_lines(superuser_client, scope_of_2000_lines, path, paging):
    started = time.perf_counter()
    response = superuser_client.get(f'{path}?{scope_of_2000_lines}{paging}')
    elapsed = time.perf_counter() - started

    assert response.status_code == 200, response.json()
    assert elapsed < 2, f'{path} took {elapsed:.2f} s'
