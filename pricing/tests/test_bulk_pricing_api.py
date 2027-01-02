"""Tests for bulk pricing (spec G2): POST /api/pricing/bulk, read back through the cabin drill-down."""
from datetime import date, timedelta

from django.utils import timezone

from catalogs.models import CustomCost
from common.testing import published
from pricing.models import CabinCostOverride, SeasonShipCost
from seasons_sailings.models import Sailing
from ships_cabins.models import Cabin, Ship


def test_prices_the_target_on_each_sailing(set_bulk_price, cabin_cost, sailing, next_sailing, premium, cabin_401,
                                           cabin_402, cabin_501, port_fees):
    """Plain_Spec's walkthrough: Premium cabins at EUR 1,000 per passenger, with port fees of EUR 50 per cabin."""
    response = set_bulk_price([sailing, next_sailing], {'category_id': str(premium.id)},
                              custom_costs=[{'custom_cost_id': str(port_fees.id), 'value': '50'}])

    assert response.status_code == 200
    body = response.json()
    assert (body['sailings'], body['cabins_priced'], body['overrides_kept']) == (2, 2, 0)
    assert body['bulk_set']['category_id'] == str(premium.id)

    cost = cabin_cost(next_sailing, cabin_402)
    assert (cost['status'], cost['source'], cost['price']['currency']) == ('priced', 'bulk', 'EUR')
    assert cost['cos'] == {'two_pax': '2050.0000', 'single': '1550.0000'}
    assert [(c['label'], c['amounts']['two_pax']) for c in cost['custom_costs']] == [('Port fees', '50.0000')]
    assert cabin_cost(sailing, cabin_501)['status'] == 'unpriced'  # a Suite, outside the target


def test_pricing_is_announced_in_real_time_for_each_sailing(set_bulk_price, sailing, next_sailing, premium, cabin_401,
                                                            cabin_402, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        set_bulk_price([sailing, next_sailing], {'category_id': str(premium.id)}, single_multiplier='1.4')
    for priced_sailing in (sailing, next_sailing):
        [(event, data)] = published(f'sailing:{priced_sailing.id}')
        assert (event, data['sailing_id']) == ('pricing.updated', str(priced_sailing.id))
        assert sorted(data['affected_cabin_ids']) == sorted([str(cabin_401.id), str(cabin_402.id)])
        assert data['summary'] == {'category_id': str(premium.id), 'deck': None, 'base_per_pax': '1000.0000',
                                   'single_multiplier': '1.4000', 'currency': 'EUR'}
    assert len(published(f'ship:{sailing.ship_id}')) == 2


def test_each_sailing_is_priced_independently(set_bulk_price, cabin_cost, sailing, next_sailing, cabin_401):
    set_bulk_price([sailing, next_sailing])
    set_bulk_price([next_sailing], base_per_pax='1200')

    assert cabin_cost(sailing, cabin_401)['price']['base_per_pax'] == '1000.0000'
    assert cabin_cost(next_sailing, cabin_401)['price']['base_per_pax'] == '1200.0000'


def test_pricing_again_replaces_the_price_and_custom_costs(set_bulk_price, cabin_cost, sailing, cabin_401,
                                                           port_fees):
    set_bulk_price([sailing], custom_costs=[{'custom_cost_id': str(port_fees.id), 'value': '50'}])
    set_bulk_price([sailing], base_per_pax='900')

    cost = cabin_cost(sailing, cabin_401)
    assert (cost['price']['base_per_pax'], cost['custom_costs']) == ('900.0000', [])
    assert SeasonShipCost.objects.count() == 1  # the first bulk set no longer prices anything, so it's gone


def test_a_bulk_set_stays_while_it_prices_some_cabins(set_bulk_price, sailing, next_sailing, cabin_401):
    set_bulk_price([sailing, next_sailing])
    set_bulk_price([sailing], base_per_pax='900')

    assert SeasonShipCost.objects.count() == 2  # the first still prices cabin 401 on the next sailing


def test_targets_a_deck_or_chosen_cabins(set_bulk_price, cabin_cost, sailing, premium, cabin_401, cabin_402,
                                         cabin_501):
    set_bulk_price([sailing], {'deck': 'Main'})
    set_bulk_price([sailing], {'category_id': str(premium.id), 'cabin_ids': [str(cabin_402.id)]},
                   base_per_pax='800')

    assert [cabin_cost(sailing, cabin)['price']['base_per_pax'] for cabin in [cabin_401, cabin_402, cabin_501]] == [
        '1000.0000', '800.0000', '1000.0000']


def test_overrides_are_kept_and_flagged_for_review(set_bulk_price, cabin_cost, sailing, cabin_401):
    set_bulk_price([sailing])
    # Saved the day before. (A test runs in one transaction, where the database's now() doesn't move.)
    CabinCostOverride.objects.create(sailing=sailing, cabin=cabin_401, base_per_pax='1500', currency='EUR',
                                     updated_at=timezone.now() - timedelta(days=1))

    response = set_bulk_price([sailing], base_per_pax='1100')

    assert response.json()['overrides_kept'] == 1
    cost = cabin_cost(sailing, cabin_401)
    assert (cost['source'], cost['price']['base_per_pax'], cost['status']) == ('override', '1500.0000', 'review')
    assert cost['review_reasons'] == ['The bulk price was set again after the override was saved']


def test_applied_custom_costs_are_offered_for_the_ship(superuser_client, set_bulk_price, sailing, ship, cabin_401,
                                                       port_fees):
    set_bulk_price([sailing], custom_costs=[{'custom_cost_id': str(port_fees.id), 'value': '50'}])

    offered = superuser_client.get(f'/api/pricing/ships/{ship.id}/custom-costs').json()['custom_costs']
    assert [cost['key'] for cost in offered] == ['port_fees']


def test_a_priced_sailing_keeps_its_ship(superuser_client, set_bulk_price, season, sailing, cabin_401):
    """Module F: once pricing refers to a sailing, its season and ship are fixed."""
    set_bulk_price([sailing])
    other_ship = Ship.objects.create(name='Ship B')
    season.ships.add(other_ship)

    response = superuser_client.put(f'/api/sailings/{sailing.id}', {
        'season_id': str(season.id), 'ship_id': str(other_ship.id), 'departure_date': '2025-10-01', 'nights': 7})

    assert response.status_code == 409


# -- Invalid requests

def test_currency_must_be_one_of_the_ships(set_bulk_price, sailing, cabin_401):
    response = set_bulk_price([sailing], currency='USD')

    assert response.status_code == 422
    assert response.json()['errors'] == [{'field': 'currency', 'message': 'USD isn\'t one of the ship\'s currencies'}]


def test_sailings_must_be_current_sailings_of_the_ship_in_the_season(set_bulk_price, season, sailing, next_sailing,
                                                                     cabin_401):
    other_ship = Ship.objects.create(name='Ship B')
    elsewhere = Sailing.objects.create(season=season, ship=other_ship, departure_date=date(2025, 10, 1), nights=7)
    Sailing.objects.filter(id=next_sailing.id).update(is_archived=True)

    response = set_bulk_price([sailing, next_sailing, elsewhere])

    assert response.status_code == 422
    assert [error['message'] for error in response.json()['errors']] == [
        f'The sailing {next_sailing.id} is archived', f'{elsewhere.id} isn\'t a sailing of this ship in this season']
    assert not SeasonShipCost.objects.exists()


def test_target_must_match_current_cabins(set_bulk_price, sailing, premium, cabin_401):
    archived = Cabin.objects.create(ship=cabin_401.ship, number='403', name='Cabin 403', category=premium,
                                    is_archived=True)

    no_match = set_bulk_price([sailing], {'deck': 'Sun'})
    chosen_archived = set_bulk_price([sailing], {'cabin_ids': [str(archived.id)]})

    assert no_match.json()['errors'] == [{'field': 'target',
                                          'message': 'No current cabin of the ship matches the target'}]
    assert chosen_archived.json()['errors'][0]['field'] == 'target.cabin_ids'


def test_custom_costs_must_be_active_and_percents_a_fraction(set_bulk_price, sailing, cabin_401, port_fees):
    service_charge = CustomCost.objects.create(key='service', label='Service', mode='percent', applies_to='per_pax')
    CustomCost.objects.filter(id=port_fees.id).update(is_active=False)

    response = set_bulk_price([sailing], custom_costs=[{'custom_cost_id': str(port_fees.id), 'value': '50'},
                                                       {'custom_cost_id': str(service_charge.id), 'value': '10'}])

    assert response.status_code == 422
    assert [error['field'] for error in response.json()['errors']] == [
        'custom_costs[0].custom_cost_id', 'custom_costs[1].value']
