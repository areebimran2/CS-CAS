from typing import List

from ninja import Query, Router, Status

from common.access import authenticated, requires
from realtime.schemas import LockIn, LockOut, LockQuery, LockResourceIn
from realtime.services import locks as service

router = Router(tags=['O1. Collaborative Locks'])


@router.get('', response=List[LockOut])
@authenticated
def list_locks(request, query: Query[LockQuery]):
    """
    Returns the locks on a sailing's cabins (`?sailing_id=`), or the lock on one resource (`?resource=`: none or
    one). A lock that expires is announced to its rooms (`lock.expired`, docs/realtime.md). The holder's name shows
    only with `lock.view_names`; others see that someone is editing.
    """
    return service.find_locks(request.auth, **query.dict())


@router.post('', response=LockOut)
@authenticated
def acquire_lock(request, payload: LockIn):
    """
    Locks a resource while you edit it, so others see who is editing (docs/realtime.md). Locks are advisory: they
    never stop a save. A lock lasts 60 seconds unless renewed: send `POST /api/locks/heartbeat` every
    `heartbeat_seconds`, and `DELETE /api/locks` when you're done. Locking what you hold already renews it.

    Locking a cabin on a sailing needs `sailings.view`, a cabin map `ships.view`, and a discount `discounts.view`
    (403); what it names must exist (404). Responds 409 `LOCKED`, saying since when, when someone else holds it.
    """
    return service.acquire_lock(request.auth, **payload.dict())


@router.post('/heartbeat', response=LockOut)
@authenticated
def renew_lock(request, payload: LockResourceIn):
    """
    Keeps your lock for another 60 seconds. Responds 409 `LOCK_LOST` when it expired or was overridden: lock it again
    with `POST /api/locks` before going on, as someone may have changed it meanwhile.
    """
    return service.renew_lock(request.auth, payload.resource)


@router.post('/override', response=LockOut)
@requires('lock.override')
def override_lock(request, payload: LockIn):
    """
    Takes a resource's lock from whoever holds it. They are told at once (`lock.stolen`), and their next heartbeat
    responds 409 `LOCK_LOST`.
    """
    return service.override_lock(request.auth, **payload.dict())


@router.delete('', response={204: None})
@authenticated
def release_lock(request, resource: str):
    """Releases your lock on a resource. Someone else's lock is left as it is."""
    service.release_lock(request.auth, resource)
    return Status(204, None)
