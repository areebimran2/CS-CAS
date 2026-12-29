"""Tests for release requests (spec I5): asking the holder of a cabin to release it."""
from datetime import timedelta

import pytest

from common.enums import HoldStatus, ReleaseRequestStatus
from common.testing import ApiClient
from selling.models import ReleaseRequest
from selling.services.holds import expire_overdue_holds
from selling.tests.conftest import SALES, add_hold

REQUESTS_URL = '/api/release-requests'


def request_url(hold):
    return f'/api/holds/{hold.id}/release-request'


@pytest.fixture
def hold(sailing, cabin_402, holder):
    return add_hold(sailing, cabin_402, holder)


@pytest.fixture
def pending(hold, other):
    return ReleaseRequest.objects.create(hold=hold, requested_by=other, reason='Client ready to book')


# -- Asking

def test_ask_the_holder_to_release(other_client, other, hold):
    response = other_client.post(request_url(hold), {'reason': 'Client ready to book'})

    assert response.status_code == 200
    body = response.json()
    assert (body['status'], body['requested_by_id'], body['reason']) == ('pending', str(other.id),
                                                                         'Client ready to book')


def test_one_pending_request_per_user_and_hold(other_client, pending):
    response = other_client.post(request_url(pending.hold), {})

    assert response.status_code == 409
    assert response.json()['type'] == 'DUPLICATE'


def test_no_request_for_your_own_hold(holder_client, hold):
    response = holder_client.post(request_url(hold), {})

    assert response.status_code == 422
    assert response.json()['errors'] == [{'field': 'hold_id', 'message': 'This is your own hold'}]


def test_no_request_for_a_hold_that_has_ended(other_client, sailing, cabin_401, holder):
    overdue = add_hold(sailing, cabin_401, holder, expires_in=-timedelta(minutes=1))

    assert other_client.post(request_url(overdue), {}).json()['type'] == 'HOLD_NOT_ACTIVE'


def test_the_holder_lists_the_requests_waiting_for_them(holder_client, holder, pending):
    items = holder_client.get(f'{REQUESTS_URL}?holder_id={holder.id}&status=pending').json()['items']

    assert [item['id'] for item in items] == [str(pending.id)]


# -- Deciding

def test_approving_releases_the_hold_and_closes_the_other_requests(holder_client, holder, make_user, pending):
    another = ReleaseRequest.objects.create(hold=pending.hold, requested_by=make_user())

    response = holder_client.post(f'{REQUESTS_URL}/{pending.id}/approve')

    assert response.status_code == 200
    assert (response.json()['status'], response.json()['decided_by_id']) == ('approved', str(holder.id))
    pending.hold.refresh_from_db()
    another.refresh_from_db()
    assert (pending.hold.status, another.status) == (HoldStatus.RELEASED, ReleaseRequestStatus.CLOSED)


def test_denying_keeps_the_hold(holder_client, pending):
    response = holder_client.post(f'{REQUESTS_URL}/{pending.id}/deny')

    assert response.json()['status'] == 'denied'
    pending.hold.refresh_from_db()
    assert pending.hold.status == HoldStatus.ACTIVE


@pytest.mark.parametrize('decision', ['approve', 'deny'])
def test_only_the_holder_or_a_supervisor_decides(other_client, make_user, pending, decision):
    supervisor = ApiClient(make_user(permissions=[*SALES, 'selling.release_any']))

    assert other_client.post(f'{REQUESTS_URL}/{pending.id}/{decision}').status_code == 403
    assert supervisor.post(f'{REQUESTS_URL}/{pending.id}/{decision}').status_code == 200


def test_a_decided_request_cannot_be_decided_again(holder_client, pending):
    holder_client.post(f'{REQUESTS_URL}/{pending.id}/deny')

    response = holder_client.post(f'{REQUESTS_URL}/{pending.id}/approve')

    assert response.status_code == 409
    assert response.json()['type'] == 'RELEASE_REQUEST_DECIDED'


def test_a_request_closes_when_its_hold_expires(holder_client, pending):
    pending.hold.expires_at -= timedelta(days=3)
    pending.hold.save()
    expire_overdue_holds()

    response = holder_client.post(f'{REQUESTS_URL}/{pending.id}/approve')

    assert response.json()['type'] == 'RELEASE_REQUEST_DECIDED'
    pending.refresh_from_db()
    assert pending.status == ReleaseRequestStatus.CLOSED
