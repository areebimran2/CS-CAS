import uuid

from ninja import Query, Router
from ninja_extra import paginate
from ninja_extra.schemas import NinjaPaginationResponseSchema

from common.access import requires
from selling.schemas import ReleaseRequestFilter, ReleaseRequestOut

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


@router.get('/{release_request_id}', response=ReleaseRequestOut)
@requires('selling.view')
def get_release_request(request, release_request_id: uuid.UUID):
    """
    Returns a release request.
    """


@router.post('/{release_request_id}/approve', response=ReleaseRequestOut)
@requires('selling.reserve')
def approve_release_request(request, release_request_id: uuid.UUID):
    """
    Approves a pending release request: the hold is released in the same transaction and the requester is
    notified. Responds 409 `RELEASE_REQUEST_DECIDED` if it was already approved or denied.
    """


@router.post('/{release_request_id}/deny', response=ReleaseRequestOut)
@requires('selling.reserve')
def deny_release_request(request, release_request_id: uuid.UUID):
    """
    Denies a pending release request. The hold stays and the requester is notified. Responds 409
    `RELEASE_REQUEST_DECIDED` if it was already approved or denied.
    """
