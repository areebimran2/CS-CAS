"""Tests for the custom costs offered for a ship's cabins (spec G2)."""
from catalogs.models import CustomCost


def ship_costs_url(ship):
    return f'/api/pricing/ships/{ship.id}/custom-costs'


def test_replace_ship_custom_costs(superuser_client, ship, port_fees):
    taxes = CustomCost.objects.create(key='taxes', label='Local taxes', mode='fixed', applies_to='per_pax')

    both = superuser_client.put(ship_costs_url(ship), {'custom_cost_ids': [str(taxes.id), str(port_fees.id)]})
    one = superuser_client.put(ship_costs_url(ship), {'custom_cost_ids': [str(taxes.id)]})

    assert [cost['label'] for cost in both.json()['custom_costs']] == ['Local taxes', 'Port fees']
    assert [cost['label'] for cost in one.json()['custom_costs']] == ['Local taxes']


def test_cost_used_in_pricing_cannot_be_removed(superuser_client, set_bulk_price, sailing, ship, cabin_401,
                                                port_fees):
    set_bulk_price([sailing], custom_costs=[{'custom_cost_id': str(port_fees.id), 'value': '50'}])

    response = superuser_client.put(ship_costs_url(ship), {'custom_cost_ids': []})

    assert response.status_code == 409
    assert response.json()['type'] == 'IN_USE'
    assert 'Port fees' in response.json()['detail']


def test_inactive_cost_cannot_be_added(superuser_client, ship, port_fees):
    CustomCost.objects.filter(id=port_fees.id).update(is_active=False)

    response = superuser_client.put(ship_costs_url(ship), {'custom_cost_ids': [str(port_fees.id)]})

    assert response.status_code == 422
    assert response.json()['errors'][0]['field'] == 'custom_cost_ids'
