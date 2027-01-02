import uuid

from django.shortcuts import get_object_or_404
from ninja import Query, Router
from ninja_extra import paginate
from ninja_extra.schemas import NinjaPaginationResponseSchema

from common.access import requires
from discounts.models import Discount
from discounts.schemas import DiscountFilter, DiscountIn, DiscountOut
from discounts.services import discounts as service

router = Router(tags=['J1. Discounts'])

# Discounts are returned with their scope, read from their targets.
DISCOUNTS = Discount.objects.prefetch_related('discounttarget_set')


@router.get('', response=NinjaPaginationResponseSchema[DiscountOut])
@requires('discounts.view')
@paginate()
def list_discounts(request, filters: Query[DiscountFilter]):
    """
    Returns discounts by start time. Filter by `?status=` (repeatable; as reported, so a discount inside its window
    is `active`), `?channel=` and `?search=` (the name).
    """
    return filters.filter(DISCOUNTS.order_by('starts_at'))


@router.post('', response=DiscountOut)
@requires('discounts.create')
def create_discount(request, payload: DiscountIn):
    """
    Creates a scheduled discount with its scope. It applies from `starts_at` (now or earlier starts it at once) until
    `ends_at`, and Sales are emailed when it starts and ends. Each scope list given narrows it: one sailing and one
    category is that category on that sailing. A fixed discount needs a currency and applies only to prices in it.
    Responds 422 for an end that isn't in the future, or a sailing, category or cabin that isn't current.
    """
    return service.create_discount(user=request.auth, **payload.dict())


@router.get('/{discount_id}', response=DiscountOut)
@requires('discounts.view')
def get_discount(request, discount_id: uuid.UUID):
    """
    Returns a discount with its scope.
    """
    return get_object_or_404(DISCOUNTS, id=discount_id)


@router.put('/{discount_id}', response=DiscountOut)
@requires('discounts.edit')
def replace_discount(request, payload: DiscountIn, discount_id: uuid.UUID):
    """
    Replaces a discount's terms and scope. While it runs, only its name and end can change, to extend or shorten it
    (409 `DISCOUNT_ACTIVE` otherwise: deactivate it and create a new one). Ended and cancelled discounts respond 409
    `DISCOUNT_ENDED`.
    """
    discount = get_object_or_404(Discount, id=discount_id)
    return service.replace_discount(discount, **payload.dict())


@router.post('/{discount_id}/activate', response=DiscountOut)
@requires('discounts.activate')
def activate_discount(request, discount_id: uuid.UUID):
    """
    Starts a scheduled discount now, before its start time, and notifies Sales. A running discount is returned as it
    is. Ended and cancelled discounts respond 409 `DISCOUNT_ENDED`.
    """
    return service.activate_discount(get_object_or_404(Discount, id=discount_id), user=request.auth)


@router.post('/{discount_id}/deactivate', response=DiscountOut)
@requires('discounts.activate')
def deactivate_discount(request, discount_id: uuid.UUID):
    """
    Cancels a discount. A running one ends now and Sales are told it has stopped; one that hasn't started is cancelled
    quietly. Ended and cancelled discounts respond 409 `DISCOUNT_ENDED`.
    """
    return service.deactivate_discount(get_object_or_404(Discount, id=discount_id), user=request.auth)
