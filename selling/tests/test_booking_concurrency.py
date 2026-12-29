"""
Two people can't book the same cabin. Both try at the same moment, each in its own transaction and database
connection: the sailing lock makes the second wait for the first, then find the cabin booked.
"""
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from django.db import connection

from common.exceptions import CabinAlreadyBookedError
from selling.models import Booking
from selling.services.bookings import create_booking
from selling.tests.conftest import price

# Real transactions, so the two attempts can block each other. The seed data is restored afterwards.
pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def test_two_people_cannot_book_the_same_cabin(holder, other, sailing, cabin_402, policy):
    price(sailing, cabin_402)
    start_together = threading.Barrier(2)

    def try_to_book(user):
        start_together.wait()
        try:
            create_booking(mode='direct', user=user, sailing_id=sailing.id, cabin_id=cabin_402.id, uc_ref='UC1',
                           occupancy='2-pax', channel='b2c', cancellation_policy_id=policy.id)
            return 'booked'
        except CabinAlreadyBookedError:
            return 'refused'
        finally:
            connection.close()  # each thread has its own connection

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(try_to_book, [holder, other]))

    assert sorted(results) == ['booked', 'refused']
    assert Booking.objects.count() == 1
