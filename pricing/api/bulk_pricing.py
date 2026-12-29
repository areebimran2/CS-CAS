from ninja import Router

from common.access import requires
from pricing.schemas import PricingBulkIn, PricingBulkOut
from pricing.services import bulk_pricing as service

router = Router(tags=['G2. Bulk Pricing & Custom Costs'])


@router.post('', response=PricingBulkOut)
@requires('pricing.edit')
def set_bulk_pricing(request, payload: PricingBulkIn):
    """
    Prices the ship's current cabins in the target (one category and/or deck, optionally narrowed to chosen cabins)
    on each chosen sailing of the season: the base cost per passenger, currency, single multiplier and custom costs.
    This replaces the cabins' earlier bulk price and custom costs on those sailings; other sailings keep theirs.
    Per-cabin overrides are kept and still decide their cabins' price. The currency must be one of the ship's, and
    custom costs the ship doesn't offer yet are added to it.
    """
    return service.set_bulk_pricing(**payload.dict(), created_by=request.auth)
