from ninja import Router

from common.access import requires
from pricing.schemas import PricingBulkIn, PricingBulkOut

router = Router(tags=['G2. Bulk Pricing & Custom Costs'])


@router.post('', response=PricingBulkOut)
@requires('pricing.edit')
def set_bulk_pricing(request, payload: PricingBulkIn):
    """
    Sets the base cost per passenger, currency, single multiplier and custom costs for the targeted cabins (by
    category, deck or selection) on each selected sailing. Per-cabin overrides are kept.
    """
