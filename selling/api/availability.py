import uuid
from typing import List

from ninja import Path, Router

from common.access import requires
from selling.schemas import CabinAvailabilityOut

router = Router(tags=['I2. Holds'])


@router.get('', response=List[CabinAvailabilityOut])
@requires('sailings.view')
def get_sailing_availability(request, sailing_id: uuid.UUID = Path(...)):
    """
    Returns each of the ship's current cabins with its status on this sailing (available, reserved or booked) and the
    hold or booking behind it. This colours the interactive cabin map, and shows whose hold can be asked to be
    released.
    """
