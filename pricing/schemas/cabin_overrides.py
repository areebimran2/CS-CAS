import uuid
from decimal import Decimal
from typing import List, Optional

from ninja import ModelSchema, Schema
from pydantic import Field
from pydantic_extra_types.currency_code import Currency

from common.enums import CustomCostAppliesTo, CustomCostMode, PriceSource, PricingStatus
from common.schemas import OptionalStr
from pricing.models import CabinCostOverride
from pricing.schemas.bulk_pricing import BasePerPax, BulkSetOut, Multiplier

# -- Requests


class CabinOverrideIn(Schema):
    """
    The cabin's own price on one sailing (fields.html G3), sent as an update: only the fields sent change. A new
    override starts from the cabin's bulk price, so a cabin without one needs `base_per_pax` and `currency`.
    """
    base_per_pax: Optional[BasePerPax] = None
    currency: Optional[Currency] = Field(default=None, description='One of the ship\'s currencies')
    single_multiplier: Optional[Multiplier] = None
    notes: OptionalStr = None


# -- Responses

class PriceOut(Schema):
    """The price in force: the override's if the cabin has one, otherwise the bulk set's."""
    base_per_pax: Decimal
    currency: str
    single_multiplier: Decimal


class CabinOverrideOut(ModelSchema):
    updated_by_id: Optional[uuid.UUID]

    class Meta:
        model = CabinCostOverride
        fields = ['base_per_pax', 'currency', 'single_multiplier', 'notes', 'updated_at']


class OccupancyAmountsOut(Schema):
    """An amount in the price's currency for two passengers, and for a single passenger."""
    two_pax: Decimal
    single: Decimal


class CabinCustomCostOut(Schema):
    custom_cost_id: uuid.UUID
    label: str
    mode: CustomCostMode
    applies_to: CustomCostAppliesTo
    value: Decimal = Field(description='An amount for a fixed cost, or a fraction of the base for a percent cost')
    currency: Optional[str] = Field(description='The currency of a fixed cost\'s amount')
    amounts: OccupancyAmountsOut = Field(description='What it adds to the cabin\'s cost')


class CabinCostOut(Schema):
    """A cabin's cost on one sailing, step by step up to the cost of sale (spec "pricing order of operations")."""
    sailing_id: uuid.UUID
    cabin_id: uuid.UUID
    status: PricingStatus
    review_reasons: List[str] = Field(description='Why the price needs checking, when the status is review')
    source: Optional[PriceSource] = Field(description='Where the price comes from; None when the cabin is unpriced')
    price: Optional[PriceOut]
    bulk_set: Optional[BulkSetOut]
    override: Optional[CabinOverrideOut]
    custom_costs: List[CabinCustomCostOut]
    cos: Optional[OccupancyAmountsOut] = Field(description='The cost of sale: the base for the occupancy plus the '
                                                           'custom costs')
