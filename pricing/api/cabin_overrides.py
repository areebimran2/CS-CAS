import uuid

from ninja import Path, Query, Router

from common.access import requires
from pricing.schemas import CabinOverrideIn, CabinPriceOut, DisplayQuery

router = Router(tags=['G3. Per-Cabin Overrides'])


@router.get('/{cabin_id}', response=CabinPriceOut)
@requires('pricing.view')
def get_cabin_price(request, display: Query[DisplayQuery], cabin_id: uuid.UUID, sailing_id: uuid.UUID = Path(...)):
    """
    The drill-down for one cabin on one sailing: base, custom costs, cost of sale, margins, rack price, discount,
    margin floor and final price for each channel.
    """


@router.put('/{cabin_id}', response=CabinPriceOut)
@requires('pricing.edit')
def replace_cabin_override(request, payload: CabinOverrideIn, cabin_id: uuid.UUID, sailing_id: uuid.UUID = Path(...)):
    """
    Sets a per-cabin price for this sailing, replacing the bulk price. The sailing's margins still apply.
    """


@router.delete('/{cabin_id}', response={204: None})
@requires('pricing.edit')
def delete_cabin_override(request, cabin_id: uuid.UUID, sailing_id: uuid.UUID = Path(...)):
    """
    Removes the cabin's override, so the bulk price applies again.
    """
