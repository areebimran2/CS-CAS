import uuid

from django.shortcuts import get_object_or_404
from ninja import Router, Status

from common.access import requires
from myauth.models import PushSubscription
from myauth.schemas import PushSubscriptionIn, PushSubscriptionOut, VapidKeyOut
from myauth.services import push as service

router = Router(tags=['N1. Browser Push'])


@router.get('/vapid-key', response=VapidKeyOut)
@requires('push.subscribe')
def get_vapid_key(request):
    """
    Returns the public VAPID key the browser passes to `PushManager.subscribe()`. Responds 503 `PUSH_NOT_CONFIGURED`
    when the server has no VAPID keys; email notifications still work.
    """
    return {'public_key': service.public_key()}


@router.get('', response=list[PushSubscriptionOut])
@requires('push.subscribe')
def list_push_subscriptions(request):
    """
    Returns the signed-in user's browser push subscriptions, one per browser they turned push on in.
    """
    return PushSubscription.objects.filter(user=request.auth).order_by('created_at')


@router.post('', response=PushSubscriptionOut)
@requires('push.subscribe')
def create_push_subscription(request, payload: PushSubscriptionIn):
    """
    Stores a browser's push subscription for the signed-in user, and turns browser push on for them
    (`preferences.opt_in_enabled`). Which events are pushed follows their notification preferences in `/api/me`. A
    browser already subscribed by someone else now belongs to this user. Responds 503 `PUSH_NOT_CONFIGURED` when the
    server has no VAPID keys.
    """
    return service.subscribe(request.auth, endpoint=str(payload.endpoint), keys=payload.keys.dict())


@router.delete('/{subscription_id}', response={204: None})
@requires('push.subscribe')
def delete_push_subscription(request, subscription_id: uuid.UUID):
    """
    Removes one of the signed-in user's push subscriptions, e.g. when they turn notifications off in that browser.
    """
    service.unsubscribe(get_object_or_404(PushSubscription, id=subscription_id, user=request.auth))
    return Status(204, None)
