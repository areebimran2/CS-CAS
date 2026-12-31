"""
Telling users about events (Plain_Spec P): by email, and by browser push to those who turned it on. Each user chooses
which events they want (fields.html A2 and N: "Notify: Cabin Available / Flash Sales / Release Requests"); the choice
covers both.

Features describe their event and who it concerns, and call notify(). It runs in the worker (Celery tasks), after
the change that caused it has committed.
"""
from django.conf import settings
from django.core.mail import EmailMessage
from django.db.models import Q

from common.enums import NotificationEvent, UserStatus
from myauth.models import PushSubscription, User
from myauth.services import push

# The preference that turns each event on or off.
PREFERENCE = {
    NotificationEvent.CABIN_AVAILABLE: 'notify_cabin_avail',
    NotificationEvent.FLASH_SALE: 'notify_flash_sale',
    NotificationEvent.RELEASE_REQUEST: 'notify_release_request',
}


def sellers():
    """The users who sell cabins (`selling.reserve`): Sales, who hear about available cabins and flash sales."""
    return _with_permission('selling.reserve')


def notify(event, users, *, subject: str, body: str, summary: str, data: dict, ttl: int) -> None:
    """
    Tell the `users` who want `event` about it: one email (`subject` and `body`, recipients in BCC so they don't see
    each other), and a push to each browser of those who turned browser push on (`subject` and the one-line `summary`,
    with the ids in `data` a client needs). The push service keeps it for `ttl` seconds for offline browsers.
    """
    wanting = User.objects.filter(id__in=[user.id for user in users], status=UserStatus.ACTIVE,
                                  **{f'preferences__{PREFERENCE[event]}': True})
    emails = sorted(set(wanting.values_list('email', flat=True)))
    if not emails:
        return
    EmailMessage(subject=subject, body=body, from_email=settings.DEFAULT_FROM_EMAIL, bcc=emails).send()
    if push.is_enabled():
        browsers = PushSubscription.objects.filter(user__in=wanting.filter(preferences__opt_in_enabled=True)
                                                   .filter(id__in=_with_permission('push.subscribe')))
        push.deliver(browsers, {'event': event, 'title': subject, 'body': summary, 'data': data}, ttl=ttl)


def _with_permission(key):
    """The users who have a permission: through one of their roles, or as superusers."""
    return User.objects.filter(Q(is_superuser=True) | Q(roles__permissions__key=key)).distinct()
