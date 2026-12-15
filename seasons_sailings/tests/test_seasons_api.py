"""
Tests for the season endpoints (spec module F1).
"""
from datetime import date

import pytest

from seasons_sailings.models import Sailing, Season
from ships_cabins.models import Ship

SEASONS_URL = '/api/seasons'


@pytest.fixture
def ship(db):
    return Ship.objects.create(name='Bellissima')


def season_payload(**overrides):
    return {'name': '2025/26', 'start_date': '2025-09-01', 'end_date': '2026-08-31',
            'default_margin_b2b': '0.15', 'default_margin_b2c': '0.25', **overrides}


def add_season(name, start, end, **fields):
    return Season.objects.create(name=name, start_date=start, end_date=end,
                                 default_margin_b2b='0.15', default_margin_b2c='0.25', **fields)


# -- Create

def test_create_season_with_its_ships(superuser_client, ship):
    """The walkthrough in Plain_Spec section T."""
    response = superuser_client.post(SEASONS_URL, season_payload(ship_ids=[str(ship.id)]))

    assert response.status_code == 200
    body = response.json()
    assert (body['name'], body['start_date'], body['end_date']) == ('2025/26', '2025-09-01', '2026-08-31')
    assert body['ship_ids'] == [str(ship.id)]


def test_overlapping_season_is_refused_naming_the_clash(superuser_client, db):
    add_season('2025 Summer', date(2025, 5, 1), date(2025, 9, 30))

    response = superuser_client.post(SEASONS_URL, season_payload(start_date='2025-08-15'))

    assert response.status_code == 409
    body = response.json()
    assert body['type'] == 'SEASON_OVERLAP'
    assert body['detail'] == "Season '2025/26' overlaps with '2025 Summer'"
    assert body['errors'] == [{'field': 'start_date', 'message': 'Overlaps from 15 August 2025 to 30 September 2025'}]


@pytest.mark.parametrize('other_start, other_end, shared', [
    # The new season (01 September 2025 to 31 August 2026) falls inside the other one: both its dates are inside.
    (date(2025, 6, 1), date(2026, 12, 31), 'from 01 September 2025 to 31 August 2026'),
    # The new season surrounds the other one: neither date is inside it, but moving either could clear it.
    (date(2025, 12, 1), date(2026, 2, 28), 'from 01 December 2025 to 28 February 2026'),
])
def test_overlap_names_both_dates_when_neither_alone_is_the_clash(superuser_client, db, other_start, other_end,
                                                                  shared):
    add_season('Other', other_start, other_end)

    response = superuser_client.post(SEASONS_URL, season_payload())

    assert response.status_code == 409
    assert response.json()['errors'] == [{'field': 'start_date', 'message': f'Overlaps {shared}'},
                                         {'field': 'end_date', 'message': f'Overlaps {shared}'}]


def test_archived_seasons_still_count_for_overlaps(superuser_client, db):
    add_season('Old', date(2025, 9, 1), date(2025, 12, 31), is_archived=True)

    assert superuser_client.post(SEASONS_URL, season_payload()).status_code == 409


def test_archived_ship_cannot_be_added(superuser_client, ship):
    Ship.objects.filter(id=ship.id).update(is_archived=True)

    response = superuser_client.post(SEASONS_URL, season_payload(ship_ids=[str(ship.id)]))

    assert response.status_code == 422
    assert response.json()['errors'][0]['field'] == 'ship_ids'
    assert not Season.objects.exists()


def test_end_before_start_is_rejected(superuser_client, db):
    response = superuser_client.post(SEASONS_URL, season_payload(end_date='2025-08-31'))

    assert response.status_code == 422
    assert response.json()['errors'][0]['field'] == 'end_date'


# -- Replace

def test_replace_keeps_a_ship_archived_since_it_was_added(superuser_client, ship):
    season = add_season('2025/26', date(2025, 9, 1), date(2026, 8, 31))
    season.ships.add(ship)
    Ship.objects.filter(id=ship.id).update(is_archived=True)

    response = superuser_client.put(f'{SEASONS_URL}/{season.id}', season_payload(name='Renamed',
                                                                                 ship_ids=[str(ship.id)]))

    assert response.status_code == 200
    assert (response.json()['name'], response.json()['ship_ids']) == ('Renamed', [str(ship.id)])


def test_ship_with_sailings_cannot_be_removed(superuser_client, ship):
    season = add_season('2025/26', date(2025, 9, 1), date(2026, 8, 31))
    season.ships.add(ship)
    Sailing.objects.create(season=season, ship=ship, departure_date=date(2025, 10, 1), nights=7)

    response = superuser_client.put(f'{SEASONS_URL}/{season.id}', season_payload(ship_ids=[]))

    assert response.status_code == 409
    assert response.json()['type'] == 'IN_USE'
    assert 'Bellissima' in response.json()['detail']
    assert list(season.ships.all()) == [ship]


def test_new_dates_must_keep_the_sailings_inside(superuser_client, ship):
    season = add_season('2025/26', date(2025, 9, 1), date(2026, 8, 31))
    season.ships.add(ship)
    Sailing.objects.create(season=season, ship=ship, departure_date=date(2025, 9, 6), nights=7)

    response = superuser_client.put(f'{SEASONS_URL}/{season.id}',
                                    season_payload(start_date='2025-10-01', ship_ids=[str(ship.id)]))

    assert response.status_code == 422
    assert response.json()['detail'].startswith('1 of the season\'s sailings would depart outside these dates')


def test_replace_may_keep_its_own_dates(superuser_client, db):
    season = add_season('2025/26', date(2025, 9, 1), date(2026, 8, 31))

    assert superuser_client.put(f'{SEASONS_URL}/{season.id}', season_payload()).status_code == 200


# -- Read

def test_validate_overlap_lists_the_shared_days(superuser_client, db):
    summer = add_season('2025 Summer', date(2025, 5, 1), date(2025, 9, 30))
    query = 'start_date=2025-09-01&end_date=2026-08-31'

    clash = superuser_client.get(f'{SEASONS_URL}/validate-overlap?{query}').json()
    own = superuser_client.get(f'{SEASONS_URL}/validate-overlap?{query}&exclude_season_id={summer.id}').json()

    assert clash['is_valid'] is False
    assert [(o['name'], o['overlap_start'], o['overlap_end']) for o in clash['overlaps']] == [
        ('2025 Summer', '2025-09-01', '2025-09-30')]
    assert own == {'is_valid': True, 'overlaps': []}


def test_list_filters(superuser_client, ship):
    winter = add_season('Winter', date(2025, 11, 1), date(2026, 3, 31))
    summer = add_season('Summer', date(2025, 4, 1), date(2025, 10, 31))
    add_season('Old', date(2024, 4, 1), date(2024, 10, 31), is_archived=True)
    summer.ships.add(ship)

    def names(query=''):
        return [s['name'] for s in superuser_client.get(f'{SEASONS_URL}{query}').json()['items']]

    assert names() == ['Summer', 'Winter']  # by start date, archived left out
    assert names('?archived=all') == ['Old', 'Summer', 'Winter']
    assert names(f'?ship_id={ship.id}') == ['Summer']
    assert names('?contains_date=2026-01-15') == ['Winter']
    assert names('?search=wint') == [winter.name]


# -- Archive and delete

def test_archive_and_unarchive(superuser_client, db):
    season = add_season('2025/26', date(2025, 9, 1), date(2026, 8, 31))

    assert superuser_client.post(f'{SEASONS_URL}/{season.id}/archive').json()['is_archived'] is True
    assert superuser_client.post(f'{SEASONS_URL}/{season.id}/unarchive').json()['is_archived'] is False


def test_delete_unused_season_with_its_ships(superuser_client, ship):
    season = add_season('2025/26', date(2025, 9, 1), date(2026, 8, 31))
    season.ships.add(ship)

    assert superuser_client.delete(f'{SEASONS_URL}/{season.id}').status_code == 204
    assert not Season.objects.exists()


def test_delete_season_with_sailings_is_refused(superuser_client, ship):
    season = add_season('2025/26', date(2025, 9, 1), date(2026, 8, 31))
    Sailing.objects.create(season=season, ship=ship, departure_date=date(2025, 10, 1), nights=7)

    response = superuser_client.delete(f'{SEASONS_URL}/{season.id}')

    assert response.status_code == 409
    assert response.json()['type'] == 'IN_USE'
