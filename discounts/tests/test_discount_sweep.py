"""
Tests for the minute-by-minute discount sweep (spec2 8: "Background worker toggles status at starts_at/ends_at ...
and emails Sales"), and the announcements it sends (spec.html 7: "opt-out respected").
"""
from datetime import timedelta
from unittest.mock import ANY

import pytest
from django.core import mail

from common.enums import DiscountStatus
from common.testing import published
from discounts import tasks
from discounts.models import Discount
from discounts.tests.conftest import add_discount
from myadmin.models import Permission
from myauth.models import PushSubscription


@pytest.fixture
def sweep(django_capture_on_commit_callbacks):
    """Run the sweep, sending its emails and real-time events as if its transaction had committed."""
    def sweep():
        with django_capture_on_commit_callbacks(execute=True):
            return tasks.update_discount_statuses()
    return sweep


def realtime_events() -> list:
    return [event for event, _ in published('company')]


def test_a_discount_whose_window_has_started_is_recorded_and_announced(sweep, sailing, sales):
    discount = add_discount(sailing, starts_in=-timedelta(seconds=1))
    add_discount(sailing, starts_in=timedelta(hours=1))  # not yet

    assert sweep() == 1
    assert sweep() == 0  # announced once

    assert Discount.objects.get(id=discount.id).status == DiscountStatus.ACTIVE
    email = mail.outbox[0]
    assert len(mail.outbox) == 1
    assert email.bcc == ['sales1@example.com', 'sales2@example.com']
    assert email.subject == 'Flash sale: Flash sale, 10% off B2B and B2C prices'
    assert f'- Sailings: Ship A, departing {sailing.departure_date:%d %B %Y}' in email.body
    assert published('company') == [('discount.activated', {
        'discount_id': str(discount.id), 'name': 'Flash sale', 'starts_at': ANY, 'ends_at': ANY})]


def test_a_discount_whose_window_has_ended_is_recorded_and_announced(sweep, sailing, sales):
    discount = add_discount(sailing, starts_in=-timedelta(days=2), lasts=timedelta(days=1),
                            status=DiscountStatus.ACTIVE)

    sweep()

    assert Discount.objects.get(id=discount.id).status == DiscountStatus.ENDED
    assert [email.subject for email in mail.outbox] == ['Flash sale ended: Flash sale']
    assert realtime_events() == ['discount.deactivated']


def test_a_discount_never_announced_as_started_ends_quietly(sweep, sailing, sales):
    discount = add_discount(sailing, starts_in=-timedelta(days=2), lasts=timedelta(days=1))  # still scheduled

    sweep()

    assert Discount.objects.get(id=discount.id).status == DiscountStatus.ENDED
    assert mail.outbox == []
    assert realtime_events() == []


def test_a_running_discount_warns_once_that_it_ends_soon(sweep, sailing):
    ending = add_discount(sailing, starts_in=-timedelta(hours=1), lasts=timedelta(hours=1, minutes=10),
                          status=DiscountStatus.ACTIVE)
    add_discount(sailing, starts_in=-timedelta(hours=1), lasts=timedelta(hours=1, minutes=20),
                 status=DiscountStatus.ACTIVE)  # 20 minutes left: not yet

    sweep()
    sweep()

    assert published('company') == [('discount.expiring', {
        'discount_id': str(ending.id), 'name': 'Flash sale', 'starts_at': ANY, 'ends_at': ANY})]


def test_a_discount_given_a_later_end_warns_again(sweep, sailing):
    discount = add_discount(sailing, starts_in=-timedelta(hours=1), lasts=timedelta(hours=1, minutes=10),
                            status=DiscountStatus.ACTIVE)
    sweep()
    Discount.objects.filter(id=discount.id).update(ends_at=discount.ends_at + timedelta(minutes=2))

    sweep()

    assert realtime_events() == ['discount.expiring', 'discount.expiring']


def test_sales_who_turned_off_flash_sales_are_not_emailed(sweep, sailing, sales, make_user):
    quiet = sales[1]
    quiet.preferences.notify_flash_sale = False
    quiet.preferences.save()
    make_user(permissions=['discounts.view'], email='viewer@example.com')  # doesn't sell cabins
    add_discount(sailing, starts_in=-timedelta(seconds=1))

    sweep()

    assert mail.outbox[0].bcc == ['sales1@example.com']


def test_sales_with_browser_push_get_a_push_until_the_sale_ends(sweep, sailing, sales, web_push):
    seller = sales[0]
    seller.preferences.opt_in_enabled = True
    seller.preferences.save()
    seller.roles.first().permissions.add(Permission.objects.get(key='push.subscribe'))
    PushSubscription.objects.create(user=seller, endpoint='https://push.example.com/1', p256dh='key', auth='secret')
    discount = add_discount(sailing, starts_in=-timedelta(seconds=1), lasts=timedelta(hours=2))

    sweep()

    assert len(web_push) == 1
    message = web_push[0]['message']
    assert (message['event'], message['data']) == ('flash_sale', {'discount_id': str(discount.id)})
    assert 7000 < web_push[0]['ttl'] <= 7200  # kept until the sale ends
