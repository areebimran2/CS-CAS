"""Who receives the emails sent to Sales (Plain_Spec P), each user's opt-outs respected."""
from django.db.models import Q

from common.enums import UserStatus
from myauth.models import User


def sales_emails(*, wants: str) -> list:
    """
    The emails of the active users who sell cabins (`selling.reserve`) and haven't turned off `wants`, one of their
    notification preferences (e.g. `notify_cabin_avail`, `notify_flash_sale`).
    """
    sellers = Q(is_superuser=True) | Q(roles__permissions__key='selling.reserve')
    users = User.objects.filter(sellers, status=UserStatus.ACTIVE, **{f'preferences__{wants}': True})
    return sorted(set(users.values_list('email', flat=True)))
