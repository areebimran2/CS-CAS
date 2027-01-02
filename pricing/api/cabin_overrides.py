import uuid

from django.shortcuts import get_object_or_404
from ninja import PatchDict, Path, Query, Router, Status

from common.access import requires
from myauth.services import profile
from pricing.schemas import CabinCostOut, CabinOverrideIn, CabinPricingOut, FXQuery
from pricing.services import cabin_overrides as service
from pricing.services import pricing
from seasons_sailings.models import Sailing
from ships_cabins.models import Cabin

router = Router(tags=['G3. Per-Cabin Overrides'])


def _sailing_and_cabin(sailing_id, cabin_id):
    """The sailing, and the cabin of its ship. 404 if either doesn't exist."""
    sailing = get_object_or_404(Sailing.objects.select_related('ship'), id=sailing_id)
    return sailing, get_object_or_404(Cabin, id=cabin_id, ship_id=sailing.ship_id)


@router.get('/{cabin_id}', response=CabinPricingOut)
@requires('pricing.view')
def get_cabin_pricing(request, query: Query[FXQuery], cabin_id: uuid.UUID, sailing_id: uuid.UUID = Path(...)):
    """
    The drill-down for one cabin on one sailing: its pricing status, the price in force and where it comes from (its
    override, or else its bulk set), its custom costs, and its cost of sale for two passengers and a single
    passenger. A `review` status comes with the reasons. A priced cabin, archived or not, also has every step to the
    final sale for each occupancy and channel (B2B, B2C), with the discounts in force now, the margins in force and
    the FX information; an unpriced one has none of these. `fx_mode` defaults to the user's preference. Responds 404
    `NOT_FOUND` for an unknown sailing or a cabin that isn't on the sailing's ship, 409 `FX_RATE_MISSING` when a price
    can't be shown in `display_currency`, and 422 `VALIDATION_FAILED` for an invalid `fx_mode` or `display_currency`.
    """
    sailing, cabin = _sailing_and_cabin(sailing_id, cabin_id)
    return pricing.cabin_pricing(sailing, cabin, fx_mode=profile.fx_mode_for(request.auth, query.fx_mode),
                                 display_currency=query.display_currency)


@router.put('/{cabin_id}', response=CabinCostOut)
@requires('pricing.edit')
def update_cabin_override(request, payload: PatchDict[CabinOverrideIn], cabin_id: uuid.UUID,
                          sailing_id: uuid.UUID = Path(...)):
    """
    Sets the cabin's own base per passenger, currency, single multiplier and notes on this sailing, instead of its
    bulk price. Only the fields sent are changed; a new override starts from the bulk price, so an unpriced cabin
    needs `base_per_pax` and `currency`. The currency must be one of the ship's. Custom costs still come from bulk
    pricing. Returns the cabin's cost; `GET` adds the sale prices.
    """
    sailing, cabin = _sailing_and_cabin(sailing_id, cabin_id)
    return service.set_cabin_override(sailing, cabin, payload, updated_by=request.auth)


@router.delete('/{cabin_id}', response={204: None})
@requires('pricing.edit')
def delete_cabin_override(request, cabin_id: uuid.UUID, sailing_id: uuid.UUID = Path(...)):
    """
    Removes the cabin's override on this sailing, so its bulk price applies again. 404 if it has none.
    """
    service.delete_cabin_override(*_sailing_and_cabin(sailing_id, cabin_id), user=request.auth)
    return Status(204, None)
