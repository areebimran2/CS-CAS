"""
Tests for signing in with SMS two-factor, refreshing the session and signing out (spec module A1).
"""
import pyotp
import pytest
from django.conf import settings

from common.testing import PASSWORD, ApiClient
from myauth.services import otp


@pytest.fixture
def client_for_flow(db):
    """A client that keeps cookies between requests, as a browser does."""
    return ApiClient()


@pytest.fixture
def sms(monkeypatch):
    """The codes sent by SMS, newest last. Replaces the SMS gateway."""
    sent = []
    monkeypatch.setattr(otp, 'send_sms', lambda device, token: sent.append(token))
    return sent


def sign_in_to_verification(client, user):
    """Log in with the email and password. Returns the verification context id."""
    login = client.post('/api/auth/login', {'email': user.email, 'password': PASSWORD})
    assert login.status_code == 200
    return login.json()['id']


def test_sms_sign_in_starts_a_session_and_sets_the_refresh_cookie(client_for_flow, make_user, sms,
                                                                    django_capture_on_commit_callbacks):
    user = make_user()
    context_id = sign_in_to_verification(client_for_flow, user)

    with django_capture_on_commit_callbacks(execute=True):
        sent = client_for_flow.post('/api/auth/2fa/sms/send', {'id': context_id})
    assert sent.status_code == 200
    context_id = sent.json()['id']  # the first SMS sets up the phone device and returns a new context id

    verified = client_for_flow.post('/api/auth/2fa/verify', {'id': context_id, 'passcode': sms[-1]})

    assert verified.status_code == 200
    assert verified.json()['access']
    assert client_for_flow.cookies[settings.REFRESH_COOKIE_KEY]['httponly']

    refreshed = client_for_flow.post('/api/auth/refresh')
    assert refreshed.status_code == 200
    assert refreshed.json()['access']

    signed_out = client_for_flow.post('/api/auth/logout')
    assert signed_out.status_code == 200
    assert client_for_flow.post('/api/auth/refresh').status_code == 401  # the session has ended


def test_wrong_code_is_rejected(client_for_flow, make_user, sms, django_capture_on_commit_callbacks):
    user = make_user()
    context_id = sign_in_to_verification(client_for_flow, user)
    with django_capture_on_commit_callbacks(execute=True):
        context_id = client_for_flow.post('/api/auth/2fa/sms/send', {'id': context_id}).json()['id']

    wrong_code = '000000' if sms[-1] != '000000' else '111111'

    response = client_for_flow.post('/api/auth/2fa/verify', {'id': context_id, 'passcode': wrong_code})

    assert response.status_code == 401
    assert response.json()['type'] == 'VERIFICATION_FAILED'


def test_authenticator_app_set_up_and_sign_in(client_for_flow, make_user):
    user = make_user(twofa_method='totp')
    context_id = sign_in_to_verification(client_for_flow, user)

    setup = client_for_flow.post('/api/auth/2fa/totp/setup', {'id': context_id})
    assert setup.status_code == 200
    url = setup.json()['otpauth_url']
    app = pyotp.parse_uri(url)  # what the user's authenticator app reads from the QR code

    confirmed = client_for_flow.post('/api/auth/2fa/totp/confirm', {'id': context_id, 'url': url,
                                                                    'passcode': app.now()})
    assert confirmed.status_code == 200

    verified = client_for_flow.post('/api/auth/2fa/verify', {'id': confirmed.json()['id'], 'passcode': app.now()})
    assert verified.status_code == 200
    assert verified.json()['access']


def test_authenticator_setup_is_refused_for_sms_users(client_for_flow, make_user):
    context_id = sign_in_to_verification(client_for_flow, make_user())  # twofa_method defaults to SMS

    response = client_for_flow.post('/api/auth/2fa/totp/setup', {'id': context_id})

    assert response.status_code == 409
    assert response.json()['type'] == 'TWO_FACTOR_SETUP'


def test_refresh_without_a_cookie_is_rejected():
    response = ApiClient().post('/api/auth/refresh')

    assert response.status_code == 401
    assert response.json()['type'] == 'NOT_AUTHENTICATED'
