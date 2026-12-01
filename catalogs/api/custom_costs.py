import uuid

from django.shortcuts import get_object_or_404
from ninja import PatchDict, Query, Router
from ninja_extra import paginate
from ninja_extra.schemas import NinjaPaginationResponseSchema

from catalogs.models import CustomCost
from catalogs.schemas import CustomCostFilter, CustomCostIn, CustomCostOut
from catalogs.services import custom_costs as service
from common.access import requires

router = Router(tags=['C3. Custom Costs'])


@router.get('', response=NinjaPaginationResponseSchema[CustomCostOut])
@requires('catalogs.view')
@paginate()
def list_custom_costs(request, filters: Query[CustomCostFilter]):
    """
    Returns the custom cost types used in pricing, by key. By default only active ones; `?active=false` lists
    inactive ones and `?active=all` both. `?search=` matches the key or label.
    """
    return filters.filter(CustomCost.objects.order_by('key'))


@router.post('', response=CustomCostOut)
@requires('catalogs.create')
def create_custom_cost(request, payload: CustomCostIn):
    """
    Create a configurable cost type.
    """
    return service.create_custom_cost(**payload.dict())


@router.get('/{custom_cost_id}', response=CustomCostOut)
@requires('catalogs.view')
def get_custom_cost(request, custom_cost_id: uuid.UUID):
    """
    Returns a custom cost.
    """


@router.put('/{custom_cost_id}', response=CustomCostOut)
@requires('catalogs.edit')
def update_custom_cost(request, payload: PatchDict[CustomCostIn], custom_cost_id: uuid.UUID):
    """
    Update an existing cost type.
    """
    custom_cost = get_object_or_404(CustomCost, id=custom_cost_id)
    return service.update_custom_cost(custom_cost, payload)


@router.delete('/{custom_cost_id}', response={204: None})
@requires('catalogs.delete')
def delete_custom_cost(request, custom_cost_id: uuid.UUID):
    """
    Deletes a custom cost that no ships or cabin pricing use. Otherwise responds 409 `IN_USE`;
    deactivate it instead.
    """
