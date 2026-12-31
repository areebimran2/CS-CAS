"""
Browser push (spec2 9: "Web Push (VAPID). Endpoint stores per user"): the browsers each user turned it on in, and
delivering a message to them. Without VAPID keys in the settings, browser push is off.
"""
import json
import logging

from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from pywebpush import WebPushException, webpush
from requests import RequestException

from common.exceptions import PushNotConfiguredError
from myauth.models import PushSubscription, UserPreference

logger = logging.getLogger(__name__)

GONE = {404, 410}  # the push service's answer for a subscription the browser has dropped


def is_enabled() -> bool:
    return bool(settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY)


def public_key() -> str:
    """The key a browser passes to PushManager.subscribe()."""
    _require_enabled()
    return settings.VAPID_PUBLIC_KEY


@transaction.atomic
def subscribe(user, *, endpoint, keys) -> PushSubscription:
    """
    Store a browser's subscription and turn browser push on for the user: subscribing is how they enable it. A browser
    already subscribed for someone else follows whoever subscribed last.
    """
    _require_enabled()
    subscription, _ = PushSubscription.objects.update_or_create(
        endpoint=endpoint, defaults={'user': user, 'p256dh': keys['p256dh'], 'auth': keys['auth']})
    UserPreference.objects.update_or_create(user=user, defaults={'opt_in_enabled': True})
    return subscription


@transaction.atomic
def unsubscribe(subscription: PushSubscription) -> None:
    subscription.delete()


def deliver(subscriptions, message: dict, *, ttl: int) -> None:
    """
    Push `message` to each browser, kept by the push service for `ttl` seconds while a browser is offline. A browser
    that has dropped its subscription is forgotten; any other failure is logged, and never stops the others.
    """
    data = json.dumps(message, cls=DjangoJSONEncoder)
    for subscription in subscriptions:
        try:
            webpush(subscription_info={'endpoint': subscription.endpoint,
                                       'keys': {'p256dh': subscription.p256dh, 'auth': subscription.auth}},
                    data=data, ttl=ttl, vapid_private_key=settings.VAPID_PRIVATE_KEY,
                    vapid_claims={'sub': settings.VAPID_SUBJECT})
        except WebPushException as exc:
            if exc.response is not None and exc.response.status_code in GONE:
                subscription.delete()
            else:
                logger.warning('Push to subscription %s failed: %s', subscription.id, exc)
        except RequestException as exc:  # the push service couldn't be reached
            logger.warning('Push to subscription %s failed: %s', subscription.id, exc)


def _require_enabled() -> None:
    if not is_enabled():
        raise PushNotConfiguredError(detail='Set VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY to turn browser push on.')
