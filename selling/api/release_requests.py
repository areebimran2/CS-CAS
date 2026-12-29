import uuid

from django.shortcuts import get_object_or_404
from ninja import Query, Router
from ninja_extra import paginate
from ninja_extra.schemas import NinjaPaginationResponseSchema

from common.access import requires
from selling.models import ReleaseRequest
from selling.schemas import ReleaseRequestFilter, ReleaseRequestOut
from selling.services import release_requests as service

router = Router(tags=['I5. Release Requests'])


@router.get('', response=NinjaPaginationResponseSchema[ReleaseRequestOut])
@requires('selling.view')
@paginate()
def list_release_requests(request, filters: Query[ReleaseRequestFilter]):
    """
    Returns release requests, newest first. Filter by hold, holder, requester or status: `?holder_id=<me>&status=
    pending` lists the requests waiting for a user's decision. Create one with
    `POST /api/holds/{hold_id}/release-request`.
    """
    return filters.filter(ReleaseRequest.objects.order_by('-created_at'))


@router.get('/{release_request_id}', response=ReleaseRequestOut)
@requires('selling.view')
def get_release_request(request, release_request_id: uuid.UUID):
    """
    Returns a release request.
    """
    return get_object_or_404(ReleaseRequest, id=release_request_id)


@router.post('/{release_request_id}/approve', response=ReleaseRequestOut)
@requires('selling.reserve')
def approve_release_request(request, release_request_id: uuid.UUID):
    """
    Approves a pending release request: the hold is released in the same transaction, which frees the cabin, and the
    hold's other pending requests are closed. Only the holder, or a user with `selling.release_any`, can decide (403).
    Responds 409 `RELEASE_REQUEST_DECIDED` if it was already approved, denied or closed.
    """
    release_request = get_object_or_404(ReleaseRequest, id=release_request_id)
    return service.approve_release_request(release_request, user=request.auth)


@router.post('/{release_request_id}/deny', response=ReleaseRequestOut)
@requires('selling.reserve')
def deny_release_request(request, release_request_id: uuid.UUID):
    """
    Denies a pending release request. The hold stays. Only the holder, or a user with `selling.release_any`, can
    decide (403). Responds 409 `RELEASE_REQUEST_DECIDED` if it was already approved, denied or closed.
    """
    release_request = get_object_or_404(ReleaseRequest, id=release_request_id)
    return service.deny_release_request(release_request, user=request.auth)
