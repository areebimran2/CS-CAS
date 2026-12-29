import uuid
from typing import List

from django.shortcuts import get_object_or_404
from ninja import Path, Router

from common.access import requires
from seasons_sailings.models import Sailing
from selling.schemas import CabinAvailabilityOut
from selling.services import availability as service

router = Router(tags=['I2. Holds'])


@router.get('', response=List[CabinAvailabilityOut])
@requires('sailings.view')
def get_sailing_availability(request, sailing_id: uuid.UUID = Path(...)):
    """
    Returns each of the ship's current cabins, by number, with its status on this sailing (available, reserved or
    booked) and the hold or booking behind it. This colours the interactive cabin map, and shows whose hold can be
    asked to be released. A hold past its expiry no longer reserves its cabin.
    """
    return service.sailing_availability(get_object_or_404(Sailing, id=sailing_id))
