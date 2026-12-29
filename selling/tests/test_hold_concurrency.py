"""
Two people can't hold the same cabin (roadmap step 2). Both try at the same moment, each in its own transaction and
database connection: the sailing lock makes the second wait for the first, then find the cabin held.
"""
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from django.db import connection

from common.exceptions import ActiveHoldExistsError
from selling.models import Hold
from selling.services.holds import create_hold

# Real transactions, so the two attempts can block each other. The seed data is restored afterwards.
pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def test_two_people_cannot_hold_the_same_cabin(holder, other, sailing, cabin_402):
    start_together = threading.Barrier(2)

    def try_to_hold(user):
        start_together.wait()
        try:
            create_hold(user=user, sailing_id=sailing.id, cabin_id=cabin_402.id, uc_ref='UC1')
            return 'held'
        except ActiveHoldExistsError:
            return 'refused'
        finally:
            connection.close()  # each thread has its own connection

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(try_to_hold, [holder, other]))

    assert sorted(results) == ['held', 'refused']
    assert Hold.objects.count() == 1
