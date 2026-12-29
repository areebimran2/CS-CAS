import uuid

from django.shortcuts import get_object_or_404
from ninja import Query, Router
from ninja_extra import paginate
from ninja_extra.schemas import NinjaPaginationResponseSchema

from catalogs.models import CancellationPolicy
from catalogs.schemas import (
    CancellationChargeQuoteOut,
    CancellationChargeQuoteQuery,
    CancellationPolicyFilter,
    CancellationPolicyIn,
    CancellationPolicyOut,
)
from catalogs.services import cancellation_policies as service
from common.access import requires

router = Router(tags=['C6. Cancellation Policies'])


@router.get('', response=NinjaPaginationResponseSchema[CancellationPolicyOut])
@requires('policies.view')
@paginate()
def list_cancellation_policies(request, filters: Query[CancellationPolicyFilter]):
    """
    Returns the cancellation policies by name, each with its tiers. By default only active ones, the policies sellers
    can choose when booking; `?active=false` lists inactive ones and `?active=all` both. `?search=` matches the name.
    """
    return filters.filter(CancellationPolicy.objects.order_by('name'))


@router.post('', response=CancellationPolicyOut)
@requires('policies.create')
def create_cancellation_policy(request, payload: CancellationPolicyIn):
    """
    Creates a cancellation policy with its tiers (charges by days before departure).
    """
    return service.create_cancellation_policy(**payload.dict())


@router.get('/{cancellation_policy_id}', response=CancellationPolicyOut)
@requires('policies.view')
def get_cancellation_policy(request, cancellation_policy_id: uuid.UUID):
    """
    Returns a cancellation policy with its tiers.
    """
    return get_object_or_404(CancellationPolicy, id=cancellation_policy_id)


@router.put('/{cancellation_policy_id}', response=CancellationPolicyOut)
@requires('policies.edit')
def replace_cancellation_policy(request, payload: CancellationPolicyIn, cancellation_policy_id: uuid.UUID):
    """
    Replaces a cancellation policy and all of its tiers. Existing bookings keep the tiers they were made under
    (copied into their snapshot).
    """
    policy = get_object_or_404(CancellationPolicy, id=cancellation_policy_id)
    return service.replace_cancellation_policy(policy, **payload.dict())


@router.delete('/{cancellation_policy_id}', response={204: None})
@requires('policies.delete')
def delete_cancellation_policy(request, cancellation_policy_id: uuid.UUID):
    """
    Deletes a cancellation policy that no booking uses. Otherwise responds 409 `IN_USE`; deactivate it instead.
    """


@router.get('/{cancellation_policy_id}/quote', response=CancellationChargeQuoteOut)
@requires('policies.view')
def quote_cancellation_charge(request, query: Query[CancellationChargeQuoteQuery], cancellation_policy_id: uuid.UUID):
    """
    Estimates a cancellation charge under this policy before any booking exists: the days before departure select
    the tier (the highest tier also covers any days beyond it), and the tier's charge type decides the amount. A
    policy with non-refundable services adds `services` in full. The charge is limited to the total. Responds 422
    when the departure is already past.
    """
    policy = get_object_or_404(CancellationPolicy, id=cancellation_policy_id)
    return service.quote_cancellation_charge(policy, departure_date=query.departure_date, today=query.today,
                                             currency=query.currency, total=query.total, cos=query.cos,
                                             services=query.services)
