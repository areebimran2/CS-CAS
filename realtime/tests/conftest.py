"""Fixtures for the real-time tests: a sailing, and a user who may listen to sailings."""
from datetime import timedelta

import pytest
from django.utils import timezone

from seasons_sailings.models import Sailing, Season
from ships_cabins.models import Ship


@pytest.fixture
def sailing(db):
    today = timezone.localdate()
    season = Season.objects.create(name='Current', start_date=today, end_date=today + timedelta(days=365),
                                   default_margin_b2b='0.15', default_margin_b2c='0.25')
    ship = Ship.objects.create(name='Ship A')
    season.ships.add(ship)
    return Sailing.objects.create(season=season, ship=ship, departure_date=today + timedelta(days=30), nights=7)


@pytest.fixture
def listener(make_user):
    return make_user(permissions=['realtime.subscribe', 'sailings.view'])
