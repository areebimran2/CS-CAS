"""
Release requests (spec I5): asking the holder of a cabin to release their hold.

The holder (or a user who may release any hold) approves or denies a pending request. Approving releases the hold,
which frees the cabin for anyone to hold; it doesn't pass the hold to the requester. A request still pending when its
hold ends some other way is closed (see holds.end_holds).

The holder is told of each request, and the requester of how it ended, by email and browser push (Plain_Spec P).

Locks are taken hold first, then request, in every function here and in holds.end_holds, so two of them can't wait
on each other.
"""
from django.db import transaction
from django.utils import timezone

from common.enums import HoldStatus, ReleaseRequestStatus
from common.exceptions import ReleaseRequestDecidedError, ValidationFailedError
from selling import tasks
from selling.models import Hold, ReleaseRequest
from selling.services import holds


@transaction.atomic
def create_release_request(hold: Hold, *, user, reason=None) -> ReleaseRequest:
    """
    Ask the holder to release a live hold. One pending request per user and hold: `uidx_release_requests_pending`
    refuses a second (409 DUPLICATE).
    """
    hold = holds.lock_live_hold(hold)
    if hold.user_id == user.id:
        raise ValidationFailedError(detail='You hold this cabin; release the hold instead.',
                                    errors=[{'field': 'hold_id', 'message': 'This is your own hold'}])
    release_request = ReleaseRequest.objects.create(hold=hold, requested_by=user, reason=reason)
    transaction.on_commit(lambda: tasks.notify_release_requested.delay(str(release_request.id)))
    return release_request


@transaction.atomic
def approve_release_request(release_request: ReleaseRequest, *, user) -> ReleaseRequest:
    """Approve a pending request, releasing its hold. Other requests waiting on the hold are closed with it."""
    release_request = _lock_pending(release_request, user)
    _decide(release_request, ReleaseRequestStatus.APPROVED, user)
    holds.end_holds([release_request.hold], HoldStatus.RELEASED, by=user)
    return release_request


@transaction.atomic
def deny_release_request(release_request: ReleaseRequest, *, user) -> ReleaseRequest:
    """Deny a pending request. The hold stays."""
    release_request = _lock_pending(release_request, user)
    _decide(release_request, ReleaseRequestStatus.DENIED, user)
    return release_request


def _lock_pending(release_request, user) -> ReleaseRequest:
    """
    The request and its hold, locked. It must still be pending, and the user must be the holder or allowed to release
    any hold.
    """
    Hold.objects.select_for_update().get(pk=release_request.hold_id)
    release_request = ReleaseRequest.objects.select_for_update().select_related('hold').get(pk=release_request.pk)
    holds.require_holder(release_request.hold, user, 'Only the holder, or a user who may release any hold, can '
                                                     'decide a release request.')
    if release_request.status != ReleaseRequestStatus.PENDING:
        raise ReleaseRequestDecidedError(detail=f'The release request is {release_request.status}.')
    return release_request


def _decide(release_request, status, user) -> None:
    """Record the holder's decision, and tell the requester once it commits."""
    release_request.status = status
    release_request.decided_by = user
    release_request.decided_at = timezone.now()
    release_request.save()
    holds.tell_requesters([release_request.id])
