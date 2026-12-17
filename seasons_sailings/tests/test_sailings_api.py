"""
Tests for the sailing endpoints (spec module F2), and the rules for editing a sailing that other records refer to.
"""
from datetime import date, timedelta

import pytest
from django.utils import timezone

from catalogs.models import CabinCategory
from common.enums import HoldStatus
from pricing.models import SailingMargin
from routes.models import Route
from seasons_sailings.models import Sailing, Season
from selling.models import Hold
from ships_cabins.models import Cabin, Ship

SAILINGS_URL = '/api/sailings'


@pytest.fixture
def season(db):
    """The season of Plain_Spec's walkthrough: 01 September 2025 to 31 August 2026."""
    return Season.objects.create(name='2025/26', start_date=date(2025, 9, 1), end_date=date(2026, 8, 31),
                                 default_margin_b2b='0.15', default_margin_b2c='0.25')


@pytest.fixture
def ship(season):
    ship = Ship.objects.create(name='Ship A')
    season.ships.add(ship)
    return ship


def sailing(season, ship, departure, nights=7, **fields):
    """A request body for a sailing."""
    return {'season_id': str(season.id), 'ship_id': str(ship.id), 'departure_date': departure, 'nights': nights,
            **fields}


def add_sailing(season, ship, departure, nights=7, **fields):
    return Sailing.objects.create(season=season, ship=ship, departure_date=departure, nights=nights, **fields)


# -- Create

def test_create_sailing(superuser_client, season, ship):
    response = superuser_client.post(SAILINGS_URL, sailing(season, ship, '2025-10-01'))

    assert response.status_code == 200
    body = response.json()
    assert (body['departure_date'], body['end_date'], body['ends_after_season']) == (
        '2025-10-01', '2025-10-08', False)


def test_ending_after_the_season_is_allowed_with_a_warning(superuser_client, season, ship):
    response = superuser_client.post(SAILINGS_URL, sailing(season, ship, '2026-08-28'))

    assert response.status_code == 200
    assert (response.json()['end_date'], response.json()['ends_after_season']) == ('2026-09-04', True)


@pytest.mark.parametrize('departure', ['2025-08-31', '2026-09-01'])
def test_departing_outside_the_season_is_rejected(superuser_client, season, ship, departure):
    response = superuser_client.post(SAILINGS_URL, sailing(season, ship, departure))

    assert response.status_code == 422
    assert response.json()['errors'][0]['field'] == 'departure_date'


def test_ship_must_be_assigned_to_the_season(superuser_client, season):
    other_ship = Ship.objects.create(name='Ship B')

    response = superuser_client.post(SAILINGS_URL, sailing(season, other_ship, '2025-10-01'))

    assert response.status_code == 422
    assert response.json()['errors'] == [{'field': 'ship_id', 'message': 'The ship isn\'t assigned to this season'}]


@pytest.mark.parametrize('archived', ['season', 'ship', 'route'])
def test_archived_season_ship_or_route_takes_no_new_sailings(superuser_client, season, ship, archived):
    route = Route.objects.create(name='Dalmatia')
    record = {'season': season, 'ship': ship, 'route': route}[archived]
    type(record).objects.filter(id=record.id).update(is_archived=True)

    response = superuser_client.post(SAILINGS_URL, sailing(season, ship, '2025-10-01', route_id=str(route.id)))

    assert response.status_code == 422
    assert response.json()['errors'][0] == {'field': f'{archived}_id', 'message': f'The {archived} is archived'}


def test_overlapping_sailing_is_refused_naming_the_clash(superuser_client, season, ship):
    add_sailing(season, ship, date(2025, 10, 1))  # at sea 1-7 October, back on the 8th

    response = superuser_client.post(SAILINGS_URL, sailing(season, ship, '2025-10-02', nights=5))

    assert response.status_code == 409
    body = response.json()
    assert body['type'] == 'SAILING_OVERLAP'
    assert body['errors'] == [{'field': 'departure_date', 'message': (
        'Overlaps the sailing departing 01 October 2025 (7 nights), from 02 October 2025 to 06 October 2025')}]


def test_ship_can_depart_on_the_day_it_returns(superuser_client, season, ship):
    add_sailing(season, ship, date(2025, 10, 1))

    assert superuser_client.post(SAILINGS_URL, sailing(season, ship, '2025-10-08')).status_code == 200


def test_archived_sailings_still_count_for_overlaps(superuser_client, season, ship):
    add_sailing(season, ship, date(2025, 10, 1), is_archived=True)

    assert superuser_client.post(SAILINGS_URL, sailing(season, ship, '2025-10-03')).status_code == 409


# -- Bulk create

def test_bulk_create_returns_the_sailings_in_order(superuser_client, season, ship):
    rows = [sailing(season, ship, '2025-10-11'), sailing(season, ship, '2025-10-04')]

    response = superuser_client.post(f'{SAILINGS_URL}/bulk', {'sailings': rows})

    assert response.status_code == 200
    assert [s['departure_date'] for s in response.json()] == ['2025-10-11', '2025-10-04']


def test_bulk_create_is_all_or_nothing_and_reports_every_row(superuser_client, season, ship):
    add_sailing(season, ship, date(2025, 10, 1))
    rows = [
        sailing(season, ship, '2025-10-20'),  # fine on its own
        sailing(season, ship, '2025-10-05'),  # overlaps the saved sailing
        sailing(season, ship, '2025-10-22'),  # overlaps row 0
        sailing(season, ship, '2026-09-05'),  # departs after the season
    ]

    response = superuser_client.post(f'{SAILINGS_URL}/bulk', {'sailings': rows})

    assert response.status_code == 422
    errors = response.json()['errors']
    assert [error['field'] for error in errors] == [
        'sailings[1].departure_date', 'sailings[2].departure_date', 'sailings[3].departure_date']
    assert errors[1]['message'] == 'Overlaps sailings[0] in this list'
    assert Sailing.objects.count() == 1  # nothing was saved, not even the valid row


# -- Checks before saving

def test_validate_overlap_reports_every_warning(superuser_client, season, ship):
    saved = add_sailing(season, ship, date(2026, 8, 22))
    query = f'season_id={season.id}&ship_id={ship.id}&departure_date=2026-08-27&nights=7'

    body = superuser_client.get(f'{SAILINGS_URL}/validate-overlap?{query}').json()
    editing = superuser_client.get(f'{SAILINGS_URL}/validate-overlap?{query}&exclude_sailing_id={saved.id}').json()

    assert body['is_valid'] is False
    assert [(o['id'], o['overlap_start'], o['overlap_end']) for o in body['overlaps']] == [
        (str(saved.id), '2026-08-27', '2026-08-28')]
    assert (body['ends_after_season'], body['departs_outside_season'], body['ship_not_in_season']) == (
        True, False, False)
    assert (editing['is_valid'], editing['overlaps'], editing['ends_after_season']) == (True, [], True)


def test_generate_weekly_sailings_with_alternating_routes(superuser_client, season, ship):
    """As in the Croatia Cruises spreadsheet: every Saturday, Dubrovnik to Split and back in turn."""
    out, back = Route.objects.create(name='Dubrovnik to Split'), Route.objects.create(name='Split to Dubrovnik')
    Season.objects.filter(id=season.id).update(end_date=date(2025, 9, 27))
    query = (f'season_id={season.id}&ship_id={ship.id}&first_departure=2025-09-06&nights=7'
             f'&rrule=FREQ=WEEKLY&route_id={out.id}&route_id={back.id}')

    response = superuser_client.get(f'{SAILINGS_URL}/generate?{query}')

    assert response.status_code == 200
    rows = response.json()
    assert [(r['departure_date'], r['route_id']) for r in rows] == [
        ('2025-09-06', str(out.id)), ('2025-09-13', str(back.id)),
        ('2025-09-20', str(out.id)), ('2025-09-27', str(back.id))]
    assert rows[-1]['ends_after_season'] is True
    assert all(r['problems'] == [] for r in rows)
    assert not Sailing.objects.exists()  # nothing is saved


def test_generated_sailings_mark_their_problems(superuser_client, season, ship):
    add_sailing(season, ship, date(2025, 9, 14))
    query = f'season_id={season.id}&ship_id={ship.id}&first_departure=2025-09-06&nights=7&rrule=FREQ=WEEKLY;COUNT=3'

    rows = superuser_client.get(f'{SAILINGS_URL}/generate?{query}').json()

    # The saved sailing is at sea 14-20 September: the 6 September one is back in time, the next two clash.
    assert [len(r['problems']) for r in rows] == [0, 1, 1]


def test_generate_rejects_an_invalid_rule(superuser_client, season, ship):
    query = f'season_id={season.id}&ship_id={ship.id}&first_departure=2025-09-06&nights=7&rrule=FREQ=SOMETIMES'

    response = superuser_client.get(f'{SAILINGS_URL}/generate?{query}')

    assert response.status_code == 422
    assert response.json()['errors'][0]['field'] == 'rrule'


# -- Editing a sailing that other records refer to

@pytest.fixture
def referred_sailing(season, ship, make_user):
    """A sailing with an active hold on one of its cabins."""
    saved = add_sailing(season, ship, date(2025, 10, 1))
    cabin = Cabin.objects.create(ship=ship, number='402', name='Cabin 402',
                                 category=CabinCategory.objects.get(name='Suite'))
    Hold.objects.create(sailing=saved, cabin=cabin, user=make_user(), uc_ref='UC-1',
                        expires_at=timezone.now() + timedelta(hours=48))
    return saved


def test_route_can_change_while_others_refer_to_the_sailing(superuser_client, season, ship, referred_sailing):
    route = Route.objects.create(name='Dalmatia')

    response = superuser_client.put(f'{SAILINGS_URL}/{referred_sailing.id}',
                                    sailing(season, ship, '2025-10-01', route_id=str(route.id)))

    assert response.status_code == 200
    assert response.json()['route_id'] == str(route.id)


def test_dates_are_fixed_while_the_sailing_has_active_holds(superuser_client, season, ship, referred_sailing):
    response = superuser_client.put(f'{SAILINGS_URL}/{referred_sailing.id}', sailing(season, ship, '2025-10-02'))

    assert response.status_code == 409
    assert response.json()['detail'] == 'The sailing\'s dates can\'t change while it has active holds.'

    Hold.objects.update(status=HoldStatus.RELEASED)
    assert superuser_client.put(f'{SAILINGS_URL}/{referred_sailing.id}',
                                sailing(season, ship, '2025-10-02')).status_code == 200


def test_ship_is_fixed_once_anything_refers_to_the_sailing(superuser_client, season, ship):
    saved = add_sailing(season, ship, date(2025, 10, 1))
    other_ship = Ship.objects.create(name='Ship B')
    season.ships.add(other_ship)
    SailingMargin.objects.create(sailing=saved, margin_b2b='0.20', margin_b2c='0.30')

    response = superuser_client.put(f'{SAILINGS_URL}/{saved.id}', sailing(season, other_ship, '2025-10-01'))

    assert response.status_code == 409
    assert response.json()['type'] == 'IN_USE'
    assert 'sailing margins' in response.json()['detail']


def test_unreferenced_sailing_can_move_to_another_ship(superuser_client, season, ship):
    saved = add_sailing(season, ship, date(2025, 10, 1))
    other_ship = Ship.objects.create(name='Ship B')
    season.ships.add(other_ship)

    response = superuser_client.put(f'{SAILINGS_URL}/{saved.id}', sailing(season, other_ship, '2025-10-01'))

    assert response.status_code == 200
    assert response.json()['ship_id'] == str(other_ship.id)


def test_edit_keeps_a_route_archived_since(superuser_client, season, ship):
    route = Route.objects.create(name='Dalmatia', is_archived=True)
    saved = add_sailing(season, ship, date(2025, 10, 1), route=route)

    response = superuser_client.put(f'{SAILINGS_URL}/{saved.id}',
                                    sailing(season, ship, '2025-10-01', nights=6, route_id=str(route.id)))

    assert response.status_code == 200


# -- List, archive and delete

def test_list_is_by_departure_and_filters(superuser_client, season, ship):
    other_ship = Ship.objects.create(name='Another ship')
    season.ships.add(other_ship)
    add_sailing(season, ship, date(2025, 10, 8))
    add_sailing(season, ship, date(2025, 10, 1))
    add_sailing(season, other_ship, date(2025, 10, 1))

    def departures(query=''):
        return [(s['departure_date'], s['ship_id']) for s in
                superuser_client.get(f'{SAILINGS_URL}{query}').json()['items']]

    assert departures() == [('2025-10-01', str(other_ship.id)), ('2025-10-01', str(ship.id)),
                            ('2025-10-08', str(ship.id))]
    assert departures(f'?ship_id={ship.id}&departure_from=2025-10-02') == [('2025-10-08', str(ship.id))]


def test_archive_and_unarchive(superuser_client, season, ship):
    saved = add_sailing(season, ship, date(2025, 10, 1))

    assert superuser_client.post(f'{SAILINGS_URL}/{saved.id}/archive').json()['is_archived'] is True
    assert superuser_client.post(f'{SAILINGS_URL}/{saved.id}/unarchive').json()['is_archived'] is False


def test_delete_unused_sailing(superuser_client, season, ship):
    saved = add_sailing(season, ship, date(2025, 10, 1))

    assert superuser_client.delete(f'{SAILINGS_URL}/{saved.id}').status_code == 204
    assert not Sailing.objects.exists()


def test_delete_sailing_with_a_hold_is_refused(superuser_client, referred_sailing):
    response = superuser_client.delete(f'{SAILINGS_URL}/{referred_sailing.id}')

    assert response.status_code == 409
    assert response.json()['type'] == 'IN_USE'
