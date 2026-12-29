import uuid

from django.shortcuts import get_object_or_404
from ninja import Path, Router

from common.access import requires
from pricing.schemas import ShipCustomCostsIn, ShipCustomCostsOut
from pricing.services import ship_custom_costs as service
from ships_cabins.models import Ship

router = Router(tags=['G2. Bulk Pricing & Custom Costs'])


@router.get('', response=ShipCustomCostsOut)
@requires('pricing.view')
def get_ship_custom_costs(request, ship_id: uuid.UUID = Path(...)):
    """
    Returns the custom costs (port fees and so on) offered for the ship's cabins, by label.
    """
    return service.custom_costs_of(get_object_or_404(Ship, id=ship_id))


@router.put('', response=ShipCustomCostsOut)
@requires('pricing.edit')
def replace_ship_custom_costs(request, payload: ShipCustomCostsIn, ship_id: uuid.UUID = Path(...)):
    """
    Replaces the custom costs offered for the ship's cabins. New ones must be active (422), and ones the ship's
    pricing uses can't be removed (409 `IN_USE`). Bulk pricing also adds the custom costs it applies.
    """
    ship = get_object_or_404(Ship, id=ship_id)
    return service.replace_ship_custom_costs(ship, payload.custom_cost_ids)
