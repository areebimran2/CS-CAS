import uuid

from django.shortcuts import get_object_or_404
from ninja import Path, Router, Status

from common.access import requires
from pricing.schemas import SailingMarginsIn, SailingMarginsOut
from pricing.services import sailing_margins as service
from seasons_sailings.models import Sailing

router = Router(tags=['G4. Margins'])


@router.get('', response=SailingMarginsOut)
@requires('pricing.view')
def get_sailing_margins(request, sailing_id: uuid.UUID = Path(...)):
    """
    Returns the B2B and B2C margins in force for the sailing: its override, or else its season's defaults.
    `overridden` is false when they are the season's defaults. Responds 404 `NOT_FOUND` for an unknown sailing.
    """
    return service.sailing_margins(get_object_or_404(Sailing, id=sailing_id))


@router.put('', response=SailingMarginsOut)
@requires('pricing.override_margin')
def replace_sailing_margins(request, payload: SailingMarginsIn, sailing_id: uuid.UUID = Path(...)):
    """
    Sets the sailing's own B2B and B2C margins, replacing its season's defaults and any earlier override. Values below
    the margin floors are accepted; prices are then raised to the floor. Responds 404 `NOT_FOUND` for an unknown
    sailing and 422 `VALIDATION_FAILED` for a missing or out-of-range margin.
    """
    return service.replace_sailing_margins(get_object_or_404(Sailing, id=sailing_id), updated_by=request.auth,
                                           **payload.dict())


@router.delete('', response={204: None})
@requires('pricing.override_margin')
def delete_sailing_margins(request, sailing_id: uuid.UUID = Path(...)):
    """
    Removes the sailing's margin override, so the season's defaults apply again. Responds 404 `NOT_FOUND` for an
    unknown sailing or one without an override.
    """
    service.delete_sailing_margins(get_object_or_404(Sailing, id=sailing_id), user=request.auth)
    return Status(204, None)
