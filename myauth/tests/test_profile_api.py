"""
Tests for the signed-in user's profile and security changes (spec module A2), and creating a superuser.
"""
import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command

from common.testing import ApiClient
from myauth.services import otp

NEW_PASSWORD = 'another-long-unusual-passphrase'


@pytest.fixture
def sms(monkeypatch):
    """The codes sent by SMS, newest last. Replaces the SMS gateway."""
    sent = []
    monkeypatch.setattr(otp, 'send_sms', lambda device, token: sent.append(token))
    return sent


def code_for(client, purpose, sms):
    """Ask for a security code by SMS and return it."""
    assert client.post('/api/me/security/sms/send', {'purpose': purpose}).status_code == 200
    return sms[-1]


# -- Profile

def test_profile_shows_who_the_user_is_and_what_they_may_do(make_user):
    user = make_user(permissions=['ships.view', 'routes.view'])

    body = ApiClient(user).get('/api/me').json()

    assert body['id'] == str(user.id)
    assert body['role']['name'].startswith('Test role')
    assert body['permissions'] == ['routes.view', 'ships.view']


def test_profile_update_changes_only_the_fields_sent(make_user):
    user = make_user(designation='Sales executive')

    response = ApiClient(user).put('/api/me', {'designation': 'Team lead', 'preferences': {'fx_mode': 'live'}})

    assert response.status_code == 200
    body = response.json()
    assert (body['first_name'], body['designation']) == ('Test', 'Team lead')
    assert body['preferences']['fx_mode'] == 'live'
    assert body['preferences']['notify_flash_sale'] is True  # not sent, unchanged


def test_profile_fields_may_not_be_blank_or_null(make_user):
    client = ApiClient(make_user())

    assert client.put('/api/me', {'first_name': '  '}).status_code == 422
    nulled = client.put('/api/me', {'preferences': {'fx_mode': None}})
    assert nulled.status_code == 422
    assert nulled.json()['errors'][0]['field'] == 'fx_mode'


# -- Security changes, each confirmed by a code sent to the phone

def test_change_email(make_user, sms):
    user = make_user()
    client = ApiClient(user)

    response = client.post('/api/me/email/change',
                           {'passcode': code_for(client, 'change-email', sms), 'email': 'new@example.com'})

    assert response.status_code == 200
    user.refresh_from_db()
    assert user.email == 'new@example.com'


def test_change_email_with_a_wrong_code_is_rejected(make_user, sms):
    client = ApiClient(make_user())
    code = code_for(client, 'change-email', sms)

    response = client.post('/api/me/email/change',
                           {'passcode': '000000' if code != '000000' else '111111', 'email': 'new@example.com'})

    assert response.status_code == 401
    assert response.json()['type'] == 'VERIFICATION_FAILED'


def test_change_phone_in_three_steps(make_user, sms):
    user = make_user()
    client = ApiClient(user)

    assert client.post('/api/me/phone/verify-old',
                       {'passcode': code_for(client, 'verify-old-phone', sms)}).status_code == 200
    assert client.post('/api/me/phone/change', {'phone': '+447911123456'}).status_code == 200
    assert client.post('/api/me/phone/verify-new', {'passcode': sms[-1]}).status_code == 200

    user.refresh_from_db()
    assert str(user.phone) == '+447911123456'


def test_new_phone_needs_the_old_one_verified_first(make_user, sms):
    response = ApiClient(make_user()).post('/api/me/phone/change', {'phone': '+447911123456'})

    assert response.status_code == 409
    assert response.json()['type'] == 'VERIFICATION_STEP_MISSING'


def test_change_password(make_user, sms, django_capture_on_commit_callbacks):
    user = make_user()
    client = ApiClient(user)
    code = code_for(client, 'change-password', sms)

    with django_capture_on_commit_callbacks(execute=True):
        response = client.post('/api/me/password/change',
                               {'passcode': code, 'password': NEW_PASSWORD, 'confirm': NEW_PASSWORD})

    assert response.status_code == 200
    user.refresh_from_db()
    assert user.check_password(NEW_PASSWORD)


def test_password_confirmation_must_match(make_user):
    response = ApiClient(make_user()).post('/api/me/password/change',
                                           {'passcode': '123456', 'password': 'one-password', 'confirm': 'another'})

    assert response.status_code == 422
    assert response.json()['errors'][0]['field'] == 'confirm'


def test_change_tfa_method(make_user, sms):
    user = make_user()
    client = ApiClient(user)

    response = client.post('/api/me/tfa-method/change',
                           {'passcode': code_for(client, 'change-tfa-method', sms), 'method': 'totp'})

    assert response.status_code == 200
    user.refresh_from_db()
    assert user.twofa_method == 'totp'


# -- Superuser

def test_createsuperuser_creates_a_superuser_with_preferences(db, monkeypatch):
    monkeypatch.setenv('DJANGO_SUPERUSER_PASSWORD', 'a-long-and-unusual-passphrase')

    call_command('createsuperuser', interactive=False, email='admin@example.com', first_name='Ada',
                 last_name='Admin', phone='+447911000002', verbosity=0)

    user = get_user_model().objects.get(email='admin@example.com')
    assert (user.is_superuser, user.is_staff) == (True, True)
    assert user.preferences.fx_mode == 'manual'
