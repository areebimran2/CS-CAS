"""
Fixtures for the discount tests: Plain_Spec T3's flash sale. Ship A sails in 30 days with cabin 401 (Premium) and
cabin 501 (Suite), both priced at EUR 1,000 per passenger, with the season's margins (B2B 15%, B2C 25%). A pricing
manager runs discounts, and two sales users receive the announcements.
"""
from datetime import timedelta

import pytest
from django.utils import timezone

from catalogs.models import CabinCategory
from common.testing import ApiClient
from discounts.models import Discount, DiscountTarget
from pricing.models import CabinCost, SeasonShipCost
from seasons_sailings.models import Sailing, Season
from ships_cabins.models import Cabin, Ship, ShipCurrency

PRICING_MANAGER = ['discounts.view', 'discounts.create', 'discounts.edit', 'discounts.activate', 'pricing.view']


@pytest.fixture
def sailing(db):
    today = timezone.localdate()
    season = Season.objects.create(name='Current', start_date=today - timedelta(days=30),
                                   end_date=today + timedelta(days=335), default_margin_b2b='0.15',
                                   default_margin_b2c='0.25')
    ship = Ship.objects.create(name='Ship A')
    ShipCurrency.objects.bulk_create([ShipCurrency(ship=ship, currency=currency) for currency in ['EUR', 'GBP']])
    season.ships.add(ship)
    return Sailing.objects.create(season=season, ship=ship, departure_date=today + timedelta(days=30), nights=7)


@pytest.fixture
def premium(db):
    return CabinCategory.objects.get(name='Premium')


@pytest.fixture
def cabin_401(sailing, premium):
    return priced(Cabin.objects.create(ship=sailing.ship, number='401', name='Cabin 401', category=premium), sailing)


@pytest.fixture
def cabin_501(sailing):
    suite = CabinCategory.objects.get(name='Suite')
    return priced(Cabin.objects.create(ship=sailing.ship, number='501', name='Cabin 501', category=suite), sailing)


def priced(cabin, sailing, currency='EUR'):
    """Give the cabin a bulk price of 1,000 per passenger on the sailing."""
    bulk_set = SeasonShipCost.objects.create(season=sailing.season, ship=sailing.ship, base_per_pax='1000',
                                             currency=currency)
    CabinCost.objects.create(sailing=sailing, cabin=cabin, season_ship_cost=bulk_set)
    return cabin


@pytest.fixture
def manager_client(make_user):
    return ApiClient(make_user(permissions=PRICING_MANAGER, email='manager@example.com'))


@pytest.fixture
def sales(make_user):
    """Two users who sell cabins, so receive flash sale announcements."""
    return [make_user(permissions=['selling.reserve'], email=f'sales{n}@example.com') for n in (1, 2)]


def october_boost(sailing, premium, **fields):
    """Plain_Spec T3: 'October Boost', 20%, B2C, all Premium cabins on the sailing; start now, end in 72 hours."""
    now = timezone.now()
    return {'name': 'October Boost', 'kind': 'percent', 'value': '0.20', 'channel': 'b2c',
            'starts_at': now.isoformat(), 'ends_at': (now + timedelta(hours=72)).isoformat(),
            'scope': {'sailing_ids': [str(sailing.id)], 'category_ids': [str(premium.id)]}, **fields}


def add_discount(sailing, *, starts_in, lasts=timedelta(hours=72), **fields):
    """A discount on the sailing saved directly, starting `starts_in` from now (negative for one already started)."""
    starts_at = timezone.now() + starts_in
    discount = Discount.objects.create(**{'name': 'Flash sale', 'kind': 'percent', 'value': '0.10',
                                          'starts_at': starts_at, 'ends_at': starts_at + lasts, **fields})
    DiscountTarget.objects.create(discount=discount, target_kind='sailing', sailing=sailing)
    return discount
