from ninja import Query, Router

from common.access import requires
from pricing.schemas import PricingFilter, PricingGraphOut, PricingLinesOut

router = Router(tags=['G1. Pricing Scope & View'])


@router.get('', response=PricingLinesOut)
@requires('pricing.view')
def get_pricing(request, filters: Query[PricingFilter]):
    """
    The pricing list view (spec section 12 `GET /pricing`): each cabin on each selected sailing with its full price
    breakdown, plus cost of sale and B2B/B2C sales totals for 2-pax and single occupancy.
    """


@router.get('/graph', response=PricingGraphOut)
@requires('pricing.view')
def get_pricing_graph(request, filters: Query[PricingFilter]):
    """
    The interactive graph view: every cabin on each selected sailing with its pricing status (priced, unpriced,
    review, overridden, archived) and coverage counts.
    """
