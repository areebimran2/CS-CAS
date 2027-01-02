"""Tests for the margins in force on a sailing (spec G4): its season's defaults, or else its own override."""
import uuid

import pytest

from common.testing import ApiClient, published
from pricing.models import SailingMargin
from reports.models import AuditLog
from seasons_sailings.models import Season

OVERRIDE = {'margin_b2b': '0.1000', 'margin_b2c': '0.2000'}


def margins_url(sailing_id):
    return f'/api/pricing/sailings/{sailing_id}/margins'


def send(client, method, sailing_id):
    """Send `method` to the sailing's margins, with a valid body for `PUT`."""
    if method == 'put':
        return client.put(margins_url(sailing_id), {'margin_b2b': '0.3', 'margin_b2c': '0.4'})
    return getattr(client, method)(margins_url(sailing_id))


def test_defaults_follow_the_season(superuser_client, season, sailing):
    before = superuser_client.get(margins_url(sailing.id)).json()
    Season.objects.filter(id=season.id).update(default_margin_b2b='0.18', default_margin_b2c='0.28')
    after = superuser_client.get(margins_url(sailing.id)).json()
    assert before == {'sailing_id': str(sailing.id), 'margin_b2b': '0.1500', 'margin_b2c': '0.2500',
                      'overridden': False}
    assert (after['margin_b2b'], after['margin_b2c'], after['overridden']) == ('0.1800', '0.2800', False)


def test_override_ignores_season_changes(superuser_client, season, sailing):
    superuser_client.put(margins_url(sailing.id), OVERRIDE)
    Season.objects.filter(id=season.id).update(default_margin_b2b='0.18', default_margin_b2c='0.28')
    margins = superuser_client.get(margins_url(sailing.id)).json()
    assert margins == {'sailing_id': str(sailing.id), **OVERRIDE, 'overridden': True}


@pytest.mark.parametrize('body', [
    {'margin_b2b': '0.1500', 'margin_b2c': '0.2500'},  # the season's defaults
    {'margin_b2b': '0.0100', 'margin_b2c': '0.0000'},  # below the default floors (0.05 and 0.10)
    {'margin_b2b': '99.9999', 'margin_b2c': '0.1234'},
])
def test_put_replaces_the_override(superuser_client, sailing, body):
    superuser_client.put(margins_url(sailing.id), OVERRIDE)
    response = superuser_client.put(margins_url(sailing.id), body)
    assert response.status_code == 200
    assert response.json() == {'sailing_id': str(sailing.id), **body, 'overridden': True}
    assert superuser_client.get(margins_url(sailing.id)).json() == response.json()
    assert SailingMargin.objects.count() == 1


def test_delete_returns_to_the_season_defaults(superuser_client, sailing):
    superuser_client.put(margins_url(sailing.id), OVERRIDE)
    response = superuser_client.delete(margins_url(sailing.id))
    margins = superuser_client.get(margins_url(sailing.id)).json()
    assert (response.status_code, response.content) == (204, b'')
    assert (margins['margin_b2b'], margins['margin_b2c'], margins['overridden']) == ('0.1500', '0.2500', False)


def test_margin_changes_are_announced_in_real_time(superuser_client, sailing, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        superuser_client.put(margins_url(sailing.id), OVERRIDE)
        superuser_client.delete(margins_url(sailing.id))
    every_cabin = {'sailing_id': str(sailing.id), 'affected_cabin_ids': None, 'summary': None}
    assert published(f'sailing:{sailing.id}') == [('pricing.updated', every_cabin)] * 2


def test_delete_without_an_override_is_not_found(superuser_client, sailing):
    response = superuser_client.delete(margins_url(sailing.id))
    assert (response.status_code, response.json()['type']) == (404, 'NOT_FOUND')
    assert superuser_client.get(margins_url(sailing.id)).json()['overridden'] is False


@pytest.mark.parametrize('body, fields', [
    ({'margin_b2c': '0.2'}, ['margin_b2b']),
    ({'margin_b2b': '0.1', 'margin_b2c': None}, ['margin_b2c']),
    ({'margin_b2b': '-0.0001', 'margin_b2c': '0.2'}, ['margin_b2b']),
    ({'margin_b2b': '0.1', 'margin_b2c': '100'}, ['margin_b2c']),
    ({'margin_b2b': '0.12345', 'margin_b2c': '0.2'}, ['margin_b2b']),
    ({}, ['margin_b2b', 'margin_b2c']),
])
def test_invalid_margins_change_nothing(superuser_client, sailing, body, fields):
    superuser_client.put(margins_url(sailing.id), OVERRIDE)
    response = superuser_client.put(margins_url(sailing.id), body)
    assert (response.status_code, response.json()['type']) == (422, 'VALIDATION_FAILED')
    assert [error['loc'][-1] for error in response.json()['errors']] == fields
    assert superuser_client.get(margins_url(sailing.id)).json() == {'sailing_id': str(sailing.id), **OVERRIDE,
                                                                    'overridden': True}


@pytest.mark.parametrize('method, permissions', [
    ('get', ['pricing.override_margin']),
    ('put', ['pricing.view']),
    ('delete', ['pricing.view']),
])
def test_each_method_needs_its_permission(make_user, superuser_client, sailing, method, permissions):
    superuser_client.put(margins_url(sailing.id), OVERRIDE)
    response = send(ApiClient(make_user(permissions=permissions)), method, sailing.id)
    assert (response.status_code, response.json()['type']) == (403, 'PERMISSION_DENIED')
    assert superuser_client.get(margins_url(sailing.id)).json() == {'sailing_id': str(sailing.id), **OVERRIDE,
                                                                    'overridden': True}


@pytest.mark.parametrize('method', ['get', 'put', 'delete'])
def test_unknown_sailing_is_not_found(superuser_client, sailing, method):
    response = send(superuser_client, method, uuid.uuid4())
    assert (response.status_code, response.json()['type']) == (404, 'NOT_FOUND')
    assert not SailingMargin.objects.exists()


def test_override_writes_no_audit_log(superuser_client, sailing):
    before = AuditLog.objects.count()
    superuser_client.put(margins_url(sailing.id), OVERRIDE)
    superuser_client.delete(margins_url(sailing.id))
    assert AuditLog.objects.count() == before
