"""
Fixtures for the selling tests: a season running now, Ship A's sailing departing in 30 days, cabins 401 and 402, and
two sales users who may hold cabins. The reserve settings are the seeded defaults: 48-hour holds, reminders 2 days
and 1 day before expiry, one extension of a day.
"""
from datetime import timedelta

import pytest
from django.utils import timezone

from catalogs.models import CabinCategory, CancellationPolicy
from common.testing import ApiClient
from seasons_sailings.models import Sailing, Season
from selling.models import Booking, Hold
from ships_cabins.models import Cabin, Ship

SALES = ['selling.view', 'selling.reserve', 'sailings.view']


@pytest.fixture
def season(db):
    today = timezone.localdate()
    return Season.objects.create(name='Current', start_date=today - timedelta(days=30),
                                 end_date=today + timedelta(days=335), default_margin_b2b='0.15',
                                 default_margin_b2c='0.25')


@pytest.fixture
def ship(season):
    ship = Ship.objects.create(name='Ship A')
    season.ships.add(ship)
    return ship


@pytest.fixture
def sailing(season, ship):
    return Sailing.objects.create(season=season, ship=ship, departure_date=timezone.localdate() + timedelta(days=30),
                                  nights=7)


@pytest.fixture
def cabin_401(ship):
    return Cabin.objects.create(ship=ship, number='401', name='Cabin 401',
                                category=CabinCategory.objects.get(name='Premium'))


@pytest.fixture
def cabin_402(ship):
    return Cabin.objects.create(ship=ship, number='402', name='Cabin 402',
                                category=CabinCategory.objects.get(name='Premium'))


@pytest.fixture
def holder(make_user):
    return make_user(permissions=SALES, email='holder@example.com')


@pytest.fixture
def other(make_user):
    return make_user(permissions=SALES, email='other@example.com')


@pytest.fixture
def holder_client(holder):
    return ApiClient(holder)


@pytest.fixture
def other_client(other):
    return ApiClient(other)


def hold_body(sailing, cabin, **fields):
    """A request body for POST /api/holds."""
    return {'sailing_id': str(sailing.id), 'cabin_id': str(cabin.id), 'uc_ref': 'UC20214568', **fields}


def add_hold(sailing, cabin, user, *, expires_in=timedelta(hours=48), **fields):
    """A hold saved directly, expiring `expires_in` from now (negative for one already past its expiry)."""
    return Hold.objects.create(sailing=sailing, cabin=cabin, user=user, uc_ref='UC1',
                               expires_at=timezone.now() + expires_in, **fields)


def add_booking(sailing, cabin, user):
    return Booking.objects.create(sailing=sailing, cabin=cabin, user=user, uc_ref='UC2', snapshot={},
                                  occupancy='2-pax', channel='b2c',
                                  cancellation_policy=CancellationPolicy.objects.create(name='Standard'))
