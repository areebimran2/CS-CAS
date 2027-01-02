"""Tests for per-cabin overrides (spec G3) and the cabin drill-down."""
from catalogs.models import ExchangeRatesManual
from common.testing import ApiClient, published
from myauth.models import UserPreference
from ships_cabins.models import Cabin, Ship


def cabin_url(sailing, cabin):
    return f'/api/pricing/sailings/{sailing.id}/cabins/{cabin.id}'


def test_override_starts_from_the_bulk_price(superuser_client, set_bulk_price, cabin_cost, sailing, cabin_401,
                                             port_fees):
    set_bulk_price([sailing], custom_costs=[{'custom_cost_id': str(port_fees.id), 'value': '50'}])

    response = superuser_client.put(cabin_url(sailing, cabin_401), {'base_per_pax': '1200', 'notes': 'Sea view'})

    assert response.status_code == 200
    cost = response.json()
    assert (cost['status'], cost['source']) == ('overridden', 'override')
    assert cost['price'] == {'base_per_pax': '1200.0000', 'currency': 'EUR', 'single_multiplier': '1.5000'}
    assert cost['cos'] == {'two_pax': '2450.0000', 'single': '1850.0000'}  # the port fees still apply
    assert cost['override']['notes'] == 'Sea view'
    assert cost == cabin_cost(sailing, cabin_401)


def test_update_changes_only_the_fields_sent(superuser_client, set_bulk_price, sailing, cabin_401):
    set_bulk_price([sailing])
    superuser_client.put(cabin_url(sailing, cabin_401), {'base_per_pax': '1200', 'notes': 'Sea view'})

    cost = superuser_client.put(cabin_url(sailing, cabin_401), {'single_multiplier': '1.00'}).json()

    assert (cost['price']['base_per_pax'], cost['price']['single_multiplier'], cost['override']['notes']) == (
        '1200.0000', '1.0000', 'Sea view')


def test_unpriced_cabin_needs_a_base_and_currency(superuser_client, sailing, cabin_401):
    missing = superuser_client.put(cabin_url(sailing, cabin_401), {'notes': 'Sea view'})
    complete = superuser_client.put(cabin_url(sailing, cabin_401), {'base_per_pax': '1200', 'currency': 'GBP'})

    assert missing.status_code == 422
    assert [error['field'] for error in missing.json()['errors']] == ['base_per_pax', 'currency']
    assert complete.status_code == 200
    assert complete.json()['price']['single_multiplier'] == '1.5000'


def test_currency_must_be_one_of_the_ships(superuser_client, set_bulk_price, sailing, cabin_401):
    set_bulk_price([sailing])

    response = superuser_client.put(cabin_url(sailing, cabin_401), {'currency': 'USD'})

    assert response.status_code == 422
    assert response.json()['errors'][0]['field'] == 'currency'


def test_delete_returns_to_the_bulk_price(superuser_client, set_bulk_price, cabin_cost, sailing, cabin_401):
    set_bulk_price([sailing])
    superuser_client.put(cabin_url(sailing, cabin_401), {'base_per_pax': '1200'})

    assert superuser_client.delete(cabin_url(sailing, cabin_401)).status_code == 204
    assert (cabin_cost(sailing, cabin_401)['source'], cabin_cost(sailing, cabin_401)['override']) == ('bulk', None)
    assert superuser_client.delete(cabin_url(sailing, cabin_401)).status_code == 404


def test_overriding_and_removing_are_announced_in_real_time(superuser_client, set_bulk_price, sailing, cabin_401,
                                                            django_capture_on_commit_callbacks):
    set_bulk_price([sailing])
    with django_capture_on_commit_callbacks(execute=True):
        superuser_client.put(cabin_url(sailing, cabin_401), {'base_per_pax': '1200'})
        superuser_client.delete(cabin_url(sailing, cabin_401))
    changed = {'sailing_id': str(sailing.id), 'affected_cabin_ids': [str(cabin_401.id)]}
    assert published(f'sailing:{sailing.id}') == [
        ('pricing.updated', {**changed, 'summary': {'category_id': None, 'deck': None, 'base_per_pax': '1200.0000',
                                                    'single_multiplier': '1.5000', 'currency': 'EUR'}}),
        ('pricing.updated', {**changed, 'summary': None}),  # priced by its bulk set again
    ]


def test_cabin_of_another_ship_is_not_found(superuser_client, sailing, premium):
    other_cabin = Cabin.objects.create(ship=Ship.objects.create(name='Ship B'), number='1', name='Cabin 1',
                                       category=premium)

    assert superuser_client.get(cabin_url(sailing, other_cabin)).status_code == 404


def test_recategorised_cabin_needs_review(set_bulk_price, cabin_cost, sailing, premium, cabin_401, cabin_501):
    set_bulk_price([sailing], {'category_id': str(premium.id)})
    Cabin.objects.filter(id=cabin_401.id).update(category=cabin_501.category)

    cost = cabin_cost(sailing, cabin_401)

    assert cost['status'] == 'review'
    assert cost['review_reasons'] == ['The cabin is no longer in the category or deck its bulk price was set for']


def test_archived_cabin_takes_no_override(superuser_client, set_bulk_price, cabin_cost, sailing, cabin_401):
    set_bulk_price([sailing])
    Cabin.objects.filter(id=cabin_401.id).update(is_archived=True)

    response = superuser_client.put(cabin_url(sailing, cabin_401), {'base_per_pax': '1200'})

    assert cabin_cost(sailing, cabin_401)['status'] == 'archived'
    assert response.json()['errors'] == [{'field': 'cabin_id', 'message': 'The cabin is archived'}]


# -- Drill-down: every step to the final sale (Req 9)

def sale(occupancy, channel, cos, margin, rack, floor, floor_price):
    """A drill-down sale entry without a discount, so the proposed and final sales are the rack price."""
    return {'occupancy': occupancy, 'channel': channel, 'cos': cos, 'margin': margin, 'rack': rack,
            'discount': None, 'proposed': rack, 'floor': floor, 'floor_price': floor_price, 'final': rack,
            'floor_applied': False}


def test_drill_down_has_the_four_sales_and_the_margins(superuser_client, set_bulk_price, sailing, cabin_401):
    set_bulk_price([sailing])

    pricing = superuser_client.get(cabin_url(sailing, cabin_401)).json()

    assert pricing['currency'] == 'EUR'
    assert pricing['sales'] == [
        sale('2-pax', 'b2b', '2000.0000', '0.1500', '2300.0000', '0.0500', '2100.0000'),
        sale('2-pax', 'b2c', '2000.0000', '0.2500', '2500.0000', '0.1000', '2200.0000'),
        sale('single', 'b2b', '1500.0000', '0.1500', '1725.0000', '0.0500', '1575.0000'),
        sale('single', 'b2c', '1500.0000', '0.2500', '1875.0000', '0.1000', '1650.0000'),
    ]
    assert pricing['margins'] == {'sailing_id': str(sailing.id), 'margin_b2b': '0.1500', 'margin_b2c': '0.2500',
                                  'overridden': False}
    assert (pricing['fx']['display_currency'], pricing['fx']['rates']) == (None, [])


def test_drill_down_uses_the_sailings_margins(superuser_client, set_bulk_price, sailing, cabin_401):
    set_bulk_price([sailing])
    superuser_client.put(f'/api/pricing/sailings/{sailing.id}/margins', {'margin_b2b': '0.10', 'margin_b2c': '0.20'})

    pricing = superuser_client.get(cabin_url(sailing, cabin_401)).json()

    assert (pricing['margins']['margin_b2b'], pricing['margins']['margin_b2c'], pricing['margins']['overridden']) == (
        '0.1000', '0.2000', True)
    assert [entry['margin'] for entry in pricing['sales']] == ['0.1000', '0.2000', '0.1000', '0.2000']
    assert pricing['sales'][0]['final'] == '2200.0000'


def test_archived_priced_cabin_keeps_its_sales(superuser_client, set_bulk_price, sailing, cabin_401):
    set_bulk_price([sailing])
    Cabin.objects.filter(id=cabin_401.id).update(is_archived=True)

    pricing = superuser_client.get(cabin_url(sailing, cabin_401)).json()

    assert (pricing['status'], len(pricing['sales'])) == ('archived', 4)


def test_display_currency_converts_only_the_sales(superuser_client, set_bulk_price, sailing, cabin_401, port_fees):
    set_bulk_price([sailing], custom_costs=[{'custom_cost_id': str(port_fees.id), 'value': '50'}])
    superuser_client.put(cabin_url(sailing, cabin_401), {'base_per_pax': '1200'})
    ExchangeRatesManual.objects.create(base='EUR', quote='GBP', rate='0.85')
    own = superuser_client.get(cabin_url(sailing, cabin_401)).json()

    shown = superuser_client.get(cabin_url(sailing, cabin_401), {'display_currency': 'GBP', 'fx_mode': 'manual'}).json()

    assert shown['currency'] == 'GBP'
    assert (shown['sales'][0]['cos'], shown['sales'][0]['final']) == ('2082.5000', '2394.8750')  # 2450, 2817.50 EUR
    assert shown['fx']['rates'] == [{'base': 'EUR', 'quote': 'GBP', 'rate': '0.85000000', 'source': 'manual',
                                     'inverse': False, 'fetched_at': None, 'is_stale': False,
                                     'manual_fallback': False}]
    for key in ['price', 'bulk_set', 'override', 'custom_costs']:
        assert shown[key] == own[key]
    assert shown['price']['currency'] == 'EUR'


def test_fx_mode_defaults_to_the_users_preference(superuser, superuser_client, set_bulk_price, sailing, cabin_401):
    set_bulk_price([sailing])
    UserPreference.objects.filter(user=superuser).update(fx_mode='live')
    ExchangeRatesManual.objects.create(base='EUR', quote='GBP', rate='0.85')

    fx = superuser_client.get(cabin_url(sailing, cabin_401), {'display_currency': 'GBP'}).json()['fx']

    assert (fx['mode'], fx['rates'][0]['manual_fallback']) == ('live', True)  # no live rate is cached


def test_unpriced_cabin_has_no_sales(superuser_client, sailing, cabin_401):
    pricing = superuser_client.get(cabin_url(sailing, cabin_401), {'display_currency': 'GBP'}).json()

    assert (pricing['status'], pricing['source'], pricing['price'], pricing['custom_costs'], pricing['cos']) == (
        'unpriced', None, None, [], None)
    assert (pricing['currency'], pricing['sales'], pricing['margins'], pricing['fx']) == (None, [], None, None)


def test_missing_rate_is_a_conflict(superuser_client, set_bulk_price, sailing, cabin_401):
    set_bulk_price([sailing])

    response = superuser_client.get(cabin_url(sailing, cabin_401), {'display_currency': 'USD'})

    assert (response.status_code, response.json()['type']) == (409, 'FX_RATE_MISSING')
    assert response.json()['errors'] == [{'field': 'display_currency', 'message': 'No EUR→USD rate'}]
    assert 'sales' not in response.json()


def test_priced_sailing_with_a_cabin_of_another_ship_is_not_found(superuser_client, set_bulk_price, sailing,
                                                                 premium):
    set_bulk_price([sailing])
    other_cabin = Cabin.objects.create(ship=Ship.objects.create(name='Ship B'), number='1', name='Cabin 1',
                                       category=premium)

    response = superuser_client.get(cabin_url(sailing, other_cabin))

    assert (response.status_code, response.json()['type']) == (404, 'NOT_FOUND')
    assert 'sales' not in response.json()


def test_drill_down_needs_pricing_view(make_user, set_bulk_price, sailing, cabin_401):
    set_bulk_price([sailing])

    denied = ApiClient(make_user(permissions=[])).get(cabin_url(sailing, cabin_401))
    allowed = ApiClient(make_user(permissions=['pricing.view'])).get(cabin_url(sailing, cabin_401))

    assert (denied.status_code, denied.json()['type']) == (403, 'PERMISSION_DENIED')
    assert 'sales' not in denied.json()
    assert (allowed.status_code, len(allowed.json()['sales'])) == (200, 4)
