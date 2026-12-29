"""
Fixtures for the pricing tests: Plain_Spec's walkthrough of pricing a ship. Season 2025/26 has two sailings of Ship A,
which uses EUR and GBP, and cabins 401 (Premium, Main deck), 402 (Premium, Lower deck) and 501 (Suite, Main deck).
"""
from datetime import date

import pytest

from catalogs.models import CabinCategory, CustomCost
from pricing.schemas import CabinCostOut
from seasons_sailings.models import Sailing, Season
from ships_cabins.models import Cabin, Ship, ShipCurrency


@pytest.fixture
def season(db):
    return Season.objects.create(name='2025/26', start_date=date(2025, 9, 1), end_date=date(2026, 8, 31),
                                 default_margin_b2b='0.15', default_margin_b2c='0.25')


@pytest.fixture
def ship(season):
    ship = Ship.objects.create(name='Ship A')
    ShipCurrency.objects.bulk_create([ShipCurrency(ship=ship, currency=currency) for currency in ['EUR', 'GBP']])
    season.ships.add(ship)
    return ship


@pytest.fixture
def sailing(season, ship):
    return Sailing.objects.create(season=season, ship=ship, departure_date=date(2025, 10, 1), nights=7)


@pytest.fixture
def next_sailing(season, ship):
    return Sailing.objects.create(season=season, ship=ship, departure_date=date(2025, 10, 8), nights=7)


@pytest.fixture
def premium(db):
    return CabinCategory.objects.get(name='Premium')


@pytest.fixture
def cabin_401(ship, premium):
    return Cabin.objects.create(ship=ship, number='401', name='Cabin 401', deck='Main', category=premium)


@pytest.fixture
def cabin_402(ship, premium):
    return Cabin.objects.create(ship=ship, number='402', name='Cabin 402', deck='Lower', category=premium)


@pytest.fixture
def cabin_501(ship):
    return Cabin.objects.create(ship=ship, number='501', name='Cabin 501', deck='Main',
                                category=CabinCategory.objects.get(name='Suite'))


@pytest.fixture
def port_fees(db):
    return CustomCost.objects.create(key='port_fees', label='Port fees', mode='fixed', applies_to='per_cabin')


@pytest.fixture
def set_bulk_price(superuser_client, season, ship):
    """
    Bulk-price the ship's cabins on the given sailings, at EUR 1,000 per passenger unless `fields` say otherwise:
        set_bulk_price([sailing], {'category_id': str(premium.id)}, base_per_pax='1200')
    """
    def set_bulk_price(sailings, target=None, **fields):
        return superuser_client.post('/api/pricing/bulk', {
            'season_id': str(season.id), 'ship_id': str(ship.id), 'sailing_ids': [str(s.id) for s in sailings],
            'target': target or {}, 'base_per_pax': '1000', 'currency': 'EUR', **fields})
    return set_bulk_price


@pytest.fixture
def cabin_cost(superuser_client):
    """
    The cabin's cost on the sailing: the `CabinCostOut` part of
    GET /api/pricing/sailings/{sailing_id}/cabins/{cabin_id}, without the sale prices the drill-down adds.
    """
    def cabin_cost(sailing, cabin):
        response = superuser_client.get(f'/api/pricing/sailings/{sailing.id}/cabins/{cabin.id}')
        assert response.status_code == 200, response.json()
        return {key: value for key, value in response.json().items() if key in CabinCostOut.model_fields}
    return cabin_cost
