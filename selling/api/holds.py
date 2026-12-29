import uuid
from typing import Optional

from django.shortcuts import get_object_or_404
from ninja import Header, Query, Router
from ninja_extra import paginate
from ninja_extra.schemas import NinjaPaginationResponseSchema

from common.access import requires
from common.schemas import ReasonIn
from selling.models import Hold
from selling.schemas import HoldFilter, HoldIn, HoldOut, ReleaseRequestOut
from selling.services import holds as service
from selling.services import release_requests

router = Router(tags=['I2. Holds'])


@router.get('', response=NinjaPaginationResponseSchema[HoldOut])
@requires('selling.view')
@paginate()
def list_holds(request, filters: Query[HoldFilter]):
    """
    Returns holds, newest first, filtered by sailing, cabin, holder, status or UC Ref. `?status=active` lists the holds
    that still hold their cabin.
    """
    return filters.filter(Hold.objects.order_by('-created_at'))


@router.post('', response=HoldOut)
@requires('selling.reserve')
def create_hold(request, payload: HoldIn,
                idempotency_key: Optional[str] = Header(default=None, alias='Idempotency-Key')):
    """
    Reserves a cabin on a sailing. The expiry comes from the reserve settings, and reminder emails are sent before it.
    Setting `expires_at` yourself needs `selling.override_hold_expiry` (403 otherwise). The sailing must be current and
    not yet departed, and the cabin a current cabin of its ship (422). Responds 409 `HOLD_EXISTS` when the cabin is
    held, the holder included (extend the hold instead, or ask for a release), and 409 `CABIN_ALREADY_BOOKED` when
    it's booked. Repeating a request with the same `Idempotency-Key` returns the first hold; using the key for another
    hold responds 409 `IDEMPOTENT_REPLAY`.
    """
    return service.create_hold(user=request.auth, idempotency_key=idempotency_key, **payload.dict())


@router.get('/{hold_id}', response=HoldOut)
@requires('selling.view')
def get_hold(request, hold_id: uuid.UUID):
    """
    Returns a hold.
    """
    return get_object_or_404(Hold, id=hold_id)


@router.post('/{hold_id}/extend', response=HoldOut)
@requires('selling.reserve')
def extend_hold(request, hold_id: uuid.UUID):
    """
    Extends the signed-in user's hold by the reserve settings' extension time, added to its current expiry. Only the
    holder can extend it (403). Responds 409 `EXTENSION_LIMIT_REACHED` when extensions aren't allowed or the hold has
    used them all, and 409 `HOLD_NOT_ACTIVE` for a hold that has ended.
    """
    return service.extend_hold(get_object_or_404(Hold, id=hold_id), user=request.auth)


@router.post('/{hold_id}/release', response=HoldOut)
@requires('selling.reserve')
def release_hold(request, hold_id: uuid.UUID):
    """
    Releases an active hold early, freeing the cabin. Holders release their own holds; releasing someone else's
    needs `selling.release_any` (403). Pending release requests for the hold are closed.
    Responds 409 `HOLD_NOT_ACTIVE` for a hold that has ended.
    """
    return service.release_hold(get_object_or_404(Hold, id=hold_id), user=request.auth)


@router.post('/{hold_id}/release-request', response=ReleaseRequestOut)
@requires('selling.reserve')
def create_release_request(request, payload: ReasonIn, hold_id: uuid.UUID):
    """
    Asks the holder to release a hold on a cabin the signed-in user wants. The holder approves or denies it under
    `/api/release-requests`. One pending request per user and hold (409 `DUPLICATE`). Responds 422 for your own hold
    and 409 `HOLD_NOT_ACTIVE` for a hold that has ended.
    """
    hold = get_object_or_404(Hold, id=hold_id)
    return release_requests.create_release_request(hold, user=request.auth, reason=payload.reason)
