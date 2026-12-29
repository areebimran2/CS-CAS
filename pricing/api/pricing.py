from django.shortcuts import get_object_or_404
from ninja import Query, Router
from ninja_extra import paginate
from ninja_extra.schemas import NinjaPaginationResponseSchema

from common.access import requires
from myauth.services import profile
from pricing.schemas import PricingFilter, PricingGraphOut, PricingLineOut, PricingTotalsFilter, PricingTotalsOut
from pricing.services import pricing as service
from seasons_sailings.models import Season
from ships_cabins.models import Ship

router = Router(tags=['G1. Pricing Scope & View'])


@router.get('', response=NinjaPaginationResponseSchema[PricingLineOut])
@requires('pricing.view')
@paginate()
def list_pricing(request, filters: Query[PricingFilter]):
    """
    The pricing lines (spec section 12 `GET /pricing`): each cabin of the ship on each selected sailing, archived ones
    included, with its price for the chosen occupancy, ordered by departure and cabin number. Every sailing of the ship
    in the season when no `sailing_id` is given. Each line carries the FX information of the rate that converted it.
    `fx_mode` defaults to the user's preference. Totals are at `GET /api/pricing/totals`. Responds 404 `NOT_FOUND` for
    an unknown season or ship, 422 `VALIDATION_FAILED` for a `sailing_id` that isn't one of the ship's sailings in the
    season, and 409 `FX_RATE_MISSING` when a price can't be shown in `display_currency`.
    """
    season = get_object_or_404(Season, id=filters.season_id)
    ship = get_object_or_404(Ship, id=filters.ship_id)
    return service.pricing_lines(season, ship, filters.sailing_id, occupancy=filters.occupancy,
                                 fx_mode=profile.fx_mode_for(request.auth, filters.fx_mode),
                                 display_currency=filters.display_currency)


@router.get('/totals', response=PricingTotalsOut)
@requires('pricing.view')
def get_pricing_totals(request, filters: Query[PricingTotalsFilter]):
    """
    The G5 totals of the scope: the cost of sale and the B2B and B2C final sales, for two passengers and a single
    passenger, one amount per currency (or one in `display_currency`), with the scope's coverage. Unpriced and archived
    cabins are left out of the totals but counted in the coverage. Every sailing of the ship in the season when no
    `sailing_id` is given; `fx_mode` defaults to the user's preference. Responds 404 `NOT_FOUND` for an unknown season
    or ship, 422 `VALIDATION_FAILED` for a `sailing_id` that isn't one of the ship's sailings in the season, and 409
    `FX_RATE_MISSING` when a price can't be shown in `display_currency`.
    """
    season = get_object_or_404(Season, id=filters.season_id)
    ship = get_object_or_404(Ship, id=filters.ship_id)
    return service.pricing_totals(season, ship, filters.sailing_id,
                                  fx_mode=profile.fx_mode_for(request.auth, filters.fx_mode),
                                  display_currency=filters.display_currency)


@router.get('/graph', response=PricingGraphOut)
@requires('pricing.view')
def get_pricing_graph(request, filters: Query[PricingFilter]):
    """
    The interactive graph view: every cabin of the ship on each selected sailing, archived ones included and not
    paginated, with its pricing status (priced, unpriced, review, overridden, archived), its B2B and B2C final sales
    for the chosen occupancy, and the coverage counts. Every sailing of the ship in the season when no `sailing_id` is
    given; `fx_mode` defaults to the user's preference. Responds 404 `NOT_FOUND` for an unknown season or ship, 422
    `VALIDATION_FAILED` for a `sailing_id` that isn't one of the ship's sailings in the season, and 409
    `FX_RATE_MISSING` when a price can't be shown in `display_currency`.
    """
    season = get_object_or_404(Season, id=filters.season_id)
    ship = get_object_or_404(Ship, id=filters.ship_id)
    return service.pricing_graph(season, ship, filters.sailing_id, occupancy=filters.occupancy,
                                 fx_mode=profile.fx_mode_for(request.auth, filters.fx_mode),
                                 display_currency=filters.display_currency)
