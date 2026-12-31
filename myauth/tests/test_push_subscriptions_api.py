"""Tests for the browsers a user receives push notifications in (spec2 9: "Endpoint stores per user")."""
import pytest

from common.testing import ApiClient
from myauth.models import PushSubscription

URL = '/api/me/push-subscriptions'


def subscription(name='laptop'):
    """A browser's subscription, as PushManager.subscribe() returns it."""
    return {'endpoint': f'https://push.example.com/{name}', 'keys': {'p256dh': 'key', 'auth': 'secret'}}


@pytest.fixture
def user(make_user):
    return make_user(permissions=['push.subscribe'])


@pytest.fixture
def client(user):
    return ApiClient(user)


def test_the_browser_gets_the_public_key(web_push, client):
    assert client.get(f'{URL}/vapid-key').json() == {'public_key': 'test-public-key'}


def test_subscribing_turns_browser_push_on(web_push, client, user):
    response = client.post(URL, subscription())

    assert response.status_code == 200
    user.preferences.refresh_from_db()
    assert user.preferences.opt_in_enabled is True
    assert [item['endpoint'] for item in client.get(URL).json()] == ['https://push.example.com/laptop']


def test_a_shared_browser_follows_whoever_subscribed_last(web_push, client, make_user):
    colleague = make_user(permissions=['push.subscribe'])
    ApiClient(colleague).post(URL, subscription())

    client.post(URL, subscription())

    assert ApiClient(colleague).get(URL).json() == []
    assert PushSubscription.objects.count() == 1


def test_only_your_own_browsers_can_be_removed(web_push, client, make_user):
    mine = client.post(URL, subscription()).json()
    colleague = ApiClient(make_user(permissions=['push.subscribe']))
    theirs = colleague.post(URL, subscription('phone')).json()

    assert client.delete(f'{URL}/{theirs["id"]}').status_code == 404
    assert client.delete(f'{URL}/{mine["id"]}').status_code == 204
    assert [item['id'] for item in colleague.get(URL).json()] == [theirs['id']]


def test_without_vapid_keys_browsers_cannot_subscribe(client):
    for response in [client.get(f'{URL}/vapid-key'), client.post(URL, subscription())]:
        assert response.status_code == 503
        assert response.json()['type'] == 'PUSH_NOT_CONFIGURED'


def test_push_needs_the_permission(web_push, make_user):
    assert ApiClient(make_user()).post(URL, subscription()).status_code == 403
