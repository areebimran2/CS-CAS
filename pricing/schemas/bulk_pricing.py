import uuid
from decimal import Decimal
from typing import Annotated, List, Optional

from ninja import ModelSchema, Schema
from pydantic import Field
from pydantic_extra_types.currency_code import Currency

from common.schemas import OptionalStr
from pricing.models import DEFAULT_SINGLE_MULTIPLIER, SeasonShipCost

BasePerPax = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=4, description='The cost per passenger')]
Multiplier = Annotated[Decimal, Field(ge=1, max_digits=6, decimal_places=4,
                                      description='What a single passenger pays, in base costs: 1.50 is +50%')]

# -- Requests


class BulkTargetIn(Schema):
    """Which of the ship's current cabins to price. The filters given combine; none means all of them."""
    category_id: Optional[uuid.UUID] = None
    deck: OptionalStr = None
    cabin_ids: Optional[List[uuid.UUID]] = Field(default=None, min_length=1, description='Chosen cabins')


class CustomCostValueIn(Schema):
    """A custom cost from the catalogue, and its value for the targeted cabins."""
    custom_cost_id: uuid.UUID
    value: Decimal = Field(ge=0, max_digits=12, decimal_places=4, description=(
        'For a fixed cost, an amount in the price\'s currency. For a percent cost, a fraction of the base: '
        '0.10 is 10%'))


class PricingBulkIn(Schema):
    season_id: uuid.UUID
    ship_id: uuid.UUID
    sailing_ids: List[uuid.UUID] = Field(min_length=1, description='Sailings of the ship in the season')
    target: BulkTargetIn = Field(default_factory=BulkTargetIn)
    base_per_pax: BasePerPax
    currency: Currency = Field(description='One of the ship\'s currencies')
    single_multiplier: Multiplier = DEFAULT_SINGLE_MULTIPLIER
    custom_costs: List[CustomCostValueIn] = Field(default=[], description=(
        'Replaces the targeted cabins\' custom costs; an empty list removes them'))


# -- Responses

class BulkSetOut(ModelSchema):
    """A bulk set: the price given to the ship's cabins of a category and/or deck in a season."""
    season_id: uuid.UUID
    ship_id: uuid.UUID
    category_id: Optional[uuid.UUID]
    created_by_id: Optional[uuid.UUID]

    class Meta:
        model = SeasonShipCost
        fields = ['id', 'deck', 'base_per_pax', 'currency', 'single_multiplier', 'created_at']


class PricingBulkOut(Schema):
    bulk_set: BulkSetOut
    sailings: int
    cabins_priced: int = Field(description='The targeted cabins, priced on each sailing')
    overrides_kept: int = Field(description='Targeted cabins whose override still decides their price on a sailing')
