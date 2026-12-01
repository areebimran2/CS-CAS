from django.db import transaction

from catalogs.models import ReserveSetting
from common.services import update_instance


def get_reserve_settings() -> ReserveSetting:
    """The reserve settings in force: the most recent row."""
    return ReserveSetting.objects.order_by('-created_at').first()


@transaction.atomic
def update_reserve_settings(changes: dict) -> ReserveSetting:
    return update_instance(get_reserve_settings(), changes)
