"""
Tests for how database errors become Problem+JSON responses (common/exceptions.py), and for delete_if_unused
(common/services.py).
"""
import json
from datetime import date

import pytest
from django.db import IntegrityError, transaction
from django.test import RequestFactory

from common.exceptions import InUseError
from common.services import delete_if_unused
from cs_cas.api import api
from routes.models import Route
from seasons_sailings.models import Sailing, Season
from ships_cabins.models import Ship

pytestmark = pytest.mark.django_db


def season(name, start, end):
    return Season.objects.create(name=name, start_date=start, end_date=end,
                                 default_margin_b2b='0.15', default_margin_b2c='0.25')


def problem_for(make_invalid_row):
    """The response the API gives for the IntegrityError that `make_invalid_row` raises."""
    with pytest.raises(IntegrityError) as caught, transaction.atomic():
        make_invalid_row()
    response = api.on_exception(RequestFactory().post('/api/seasons'), caught.value)
    return response.status_code, json.loads(response.content)


def test_an_overlap_caught_by_the_exclusion_constraint_is_season_overlap():
    season('2025/26', date(2025, 9, 1), date(2026, 8, 31))

    status, body = problem_for(lambda: season('2026/27', date(2026, 8, 1), date(2027, 8, 31)))

    assert (status, body['type']) == (409, 'SEASON_OVERLAP')


def test_a_check_constraint_is_validation_failed_naming_its_fields():
    status, body = problem_for(lambda: season('Backwards', date(2026, 1, 2), date(2026, 1, 1)))

    assert (status, body['type']) == (422, 'VALIDATION_FAILED')
    assert [error['field'] for error in body['errors']] == ['start_date', 'end_date']


def test_delete_if_unused_counts_set_null_references_as_use():
    """A sailing's route is SET_NULL, so deleting the route would quietly clear it; it must count as in use."""
    route = Route.objects.create(name='Dalmatia')
    Sailing.objects.create(season=season('2025/26', date(2025, 9, 1), date(2026, 8, 31)),
                           ship=Ship.objects.create(name='Ship A'), route=route,
                           departure_date=date(2025, 10, 1), nights=7)

    with pytest.raises(InUseError):
        delete_if_unused(route)

    assert Route.objects.filter(id=route.id).exists()
