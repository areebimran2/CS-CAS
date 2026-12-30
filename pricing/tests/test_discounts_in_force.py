"""
The discount selector against the database (Requirement 6): the time window and status decide which discounts are in
force (D6), choosing writes nothing, `both` is not a channel a price is for, and a sailing target plus a category
target mean that category on that sailing (D4).
"""
from datetime import datetime, timedelta, timezone

import pytest

from common.enums import DiscountStatus, DiscountTargetKind
from common.exceptions import ValidationFailedError
from discounts.models import Discount, DiscountTarget
from pricing.services.discounts_in_force import discount_candidates, discount_in_force

STARTS_AT = datetime(2025, 9, 1, tzinfo=timezone.utc)
ENDS_AT = datetime(2025, 9, 30, tzinfo=timezone.utc)
INSIDE = STARTS_AT + timedelta(days=10)


def make_discount(*, sailings=(), categories=(), cabins=(), **fields):
    """A 10% discount for both channels during September 2025, with a target for each sailing, category and cabin."""
    discount = Discount.objects.create(**{'name': 'Autumn offer', 'kind': 'percent', 'value': '0.10',
                                          'starts_at': STARTS_AT, 'ends_at': ENDS_AT, **fields})
    DiscountTarget.objects.bulk_create(
        [DiscountTarget(discount=discount, target_kind=DiscountTargetKind.SAILING, sailing=s) for s in sailings]
        + [DiscountTarget(discount=discount, target_kind=DiscountTargetKind.CATEGORY, category=c) for c in categories]
        + [DiscountTarget(discount=discount, target_kind=DiscountTargetKind.CABIN, cabin=c) for c in cabins])
    return discount


def in_force(sailing, cabin, moment, channel='b2c'):
    """The discount the selector chooses for the cabin on the sailing at `moment`, or None."""
    return discount_in_force(discount_candidates([sailing], [cabin], moment), sailing, cabin, channel, 'EUR')


def test_in_force_at_exactly_starts_at(sailing, cabin_401):
    discount = make_discount(cabins=[cabin_401])
    assert in_force(sailing, cabin_401, STARTS_AT) == discount


def test_out_of_force_at_exactly_ends_at(sailing, cabin_401):
    make_discount(cabins=[cabin_401])
    assert in_force(sailing, cabin_401, ENDS_AT) is None


@pytest.mark.parametrize('status', [DiscountStatus.ENDED, DiscountStatus.CANCELLED])
def test_ended_and_cancelled_never_chosen_inside_their_window(sailing, cabin_401, status):
    make_discount(cabins=[cabin_401], status=status)
    assert in_force(sailing, cabin_401, INSIDE) is None


def test_selection_leaves_the_stored_status_unchanged(sailing, cabin_401):
    started = make_discount(cabins=[cabin_401])
    passed = make_discount(cabins=[cabin_401], status=DiscountStatus.ACTIVE)

    assert in_force(sailing, cabin_401, INSIDE) is not None
    assert in_force(sailing, cabin_401, ENDS_AT + timedelta(days=1)) is None

    started.refresh_from_db()
    passed.refresh_from_db()
    assert (started.status, passed.status) == (DiscountStatus.SCHEDULED, DiscountStatus.ACTIVE)


def test_both_is_rejected_as_a_channel(sailing, cabin_401):
    make_discount(cabins=[cabin_401])
    with pytest.raises(ValidationFailedError):
        in_force(sailing, cabin_401, INSIDE, channel='both')


def test_premium_cabins_on_the_01_october_sailing(sailing, next_sailing, premium, cabin_401, cabin_402, cabin_501):
    discount = make_discount(sailings=[sailing], categories=[premium])
    candidates = discount_candidates([sailing, next_sailing], [cabin_401, cabin_402, cabin_501], INSIDE)

    assert discount_in_force(candidates, sailing, cabin_401, 'b2c', 'EUR') == discount
    assert discount_in_force(candidates, sailing, cabin_402, 'b2c', 'EUR') == discount  # also Premium, on another deck
    assert discount_in_force(candidates, sailing, cabin_501, 'b2c', 'EUR') is None  # Suite
    assert discount_in_force(candidates, next_sailing, cabin_401, 'b2c', 'EUR') is None  # 08 October
