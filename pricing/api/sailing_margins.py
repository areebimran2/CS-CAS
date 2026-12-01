import uuid

from ninja import Path, Router

from common.access import requires
from pricing.schemas import SailingMarginsIn, SailingMarginsOut

router = Router(tags=['G4. Margins'])


@router.get('', response=SailingMarginsOut)
@requires('pricing.view')
def get_sailing_margins(request, sailing_id: uuid.UUID = Path(...)):
    """
    Returns the B2B and B2C margins in force for the sailing: its override, or else its season's defaults.
    """


@router.put('', response=SailingMarginsOut)
@requires('pricing.override_margin')
def replace_sailing_margins(request, payload: SailingMarginsIn, sailing_id: uuid.UUID = Path(...)):
    """
    Overrides the season's default margins for this sailing.
    """


@router.delete('', response={204: None})
@requires('pricing.override_margin')
def delete_sailing_margins(request, sailing_id: uuid.UUID = Path(...)):
    """
    Removes the sailing's margin override, so the season's defaults apply again.
    """
