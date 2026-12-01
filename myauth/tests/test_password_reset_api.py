"""
Tests for resetting a forgotten password (spec module A1).
"""
import re

from common.testing import PASSWORD, ApiClient

NEW_PASSWORD = 'another-long-unusual-passphrase'


def reset_details(email_body):
    """The verification context id and token from the reset email."""
    return (re.search(r'VERIFICATION CONTEXT: (\S+)', email_body).group(1),
            re.search(r'TOKEN: (\S+)', email_body).group(1))


def test_reset_with_the_emailed_token_sets_the_new_password(make_user, mailoutbox):
    user = make_user()

    forgot = ApiClient().post('/api/auth/password/forgot', {'email': user.email})
    assert forgot.status_code == 200
    context_id, token = reset_details(mailoutbox[-1].body)

    reset = ApiClient().post('/api/auth/password/reset', {'id': context_id, 'token': token, 'password': NEW_PASSWORD})

    assert reset.status_code == 200
    user.refresh_from_db()
    assert user.check_password(NEW_PASSWORD)


def test_forgot_password_does_not_reveal_whether_the_email_has_an_account(make_user, mailoutbox):
    user = make_user()
    client = ApiClient()

    unknown = client.post('/api/auth/password/forgot', {'email': 'nobody@example.com'})
    first = client.post('/api/auth/password/forgot', {'email': user.email})
    repeated = client.post('/api/auth/password/forgot', {'email': user.email})  # within the 15 minutes

    assert [r.status_code for r in (unknown, first, repeated)] == [200, 200, 200]
    assert unknown.json() == first.json() == repeated.json()
    assert len(mailoutbox) == 1


def test_reset_with_a_wrong_token_is_rejected(make_user, mailoutbox):
    user = make_user()
    ApiClient().post('/api/auth/password/forgot', {'email': user.email})
    context_id, _ = reset_details(mailoutbox[-1].body)

    response = ApiClient().post('/api/auth/password/reset',
                                {'id': context_id, 'token': 'wrong-token', 'password': NEW_PASSWORD})

    assert response.status_code == 401
    assert response.json()['type'] == 'VERIFICATION_FAILED'
    user.refresh_from_db()
    assert user.check_password(PASSWORD)
