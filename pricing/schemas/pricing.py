"""
Schemas for the pricing views, margins and totals (fields.html G1, G4, G5) and list pricing (H). Bulk pricing (G2)
and per-cabin overrides (G3) have their own files.

Amounts are decimal strings to 4 decimal places (`"2050.0000"`), next to one `currency` field per object, because
every amount in a line, cell or drill-down is in the same currency. Totals can hold several currencies, so they use
`Money`.
"""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import List, Optional

from ninja import Schema
from pydantic import Field
from pydantic_extra_types.currency_code import Currency

from common.enums import DiscountKind, FXMode, FXRateSource, Occupancy, PriceSource, PricingStatus, SalesChannel
from common.schemas import Margin, Money
from pricing.schemas.cabin_overrides import CabinCostOut
from ships_cabins.schemas import CabinOut

# -- Shared inputs

class FXQuery(Schema):
    """How amounts are shown. Conversion is for display only; stored prices keep their currency."""
    fx_mode: Optional[FXMode] = Field(default=None, description='Defaults to the user\'s preference')
    display_currency: Optional[Currency] = Field(default=None, description='Defaults to each price\'s own currency')


class DisplayQuery(FXQuery):
    occupancy: Occupancy = Occupancy.TWO_PAX


class PricingTotalsFilter(FXQuery):
    """The season, ship and sailings the totals cover (spec G1). Totals cover both occupancies."""
    season_id: uuid.UUID
    ship_id: uuid.UUID
    sailing_id: List[uuid.UUID] = Field(default=[], description='Repeatable. Empty means every sailing in scope')


class PricingFilter(DisplayQuery, PricingTotalsFilter):
    """The season, ship and sailings a pricing screen covers (spec G1), and the occupancy shown."""


# -- Shared outputs

class RateOut(Schema):
    base: Currency
    quote: Currency
    rate: Decimal = Field(description='To 8 decimal places')
    source: FXRateSource
    inverse: bool = Field(description='Calculated as 1 ÷ the rate from quote to base')
    fetched_at: Optional[datetime] = Field(description='When a live rate was fetched; None otherwise')
    is_stale: bool
    manual_fallback: bool = Field(description='Live mode used the manual rate, as no live rate is cached')


class FXInfoOut(Schema):
    """How the amounts in a response were converted (fields.html G4: live rate timestamp and stale warning)."""
    mode: FXMode
    display_currency: Optional[Currency]
    rates: List[RateOut]
    rates_fetched_at: Optional[datetime] = Field(description='When the oldest live rate used was fetched')
    is_stale: bool


class OccupancyTotalsOut(Schema):
    """Totals for one occupancy. One amount per currency; a single amount when `display_currency` is set."""
    cos: List[Money]
    sales_b2b: List[Money]
    sales_b2c: List[Money]


class PriceTotalsOut(Schema):
    """Cost of sale and sales totals for 2-pax and single occupancy (fields.html G5)."""
    two_pax: OccupancyTotalsOut
    single: OccupancyTotalsOut


class CoverageOut(Schema):
    cabins_total: int
    priced: int
    unpriced: int
    review: int
    overridden: int
    archived: int


# -- G1, G3. Prices step by step

class AppliedDiscountOut(Schema):
    discount_id: uuid.UUID
    name: str
    kind: DiscountKind
    value: Decimal = Field(description='A fraction for a percent discount, an amount for a fixed one')


class ChannelPriceOut(Schema):
    """One channel's price for one occupancy (a pricing line)."""
    margin: Decimal
    rack: Decimal
    discount: Optional[AppliedDiscountOut]
    floor_applied: bool = Field(description='The margin floor set the final sale, above the discounted price')
    final: Decimal


class SalePriceOut(ChannelPriceOut):
    """Every step for one occupancy and channel (the drill-down)."""
    occupancy: Occupancy
    channel: SalesChannel
    cos: Decimal
    proposed: Decimal = Field(description='The rack price after the discount')
    floor: Decimal = Field(description='The minimum margin')
    floor_price: Decimal


# -- G4. Sailing margins

class SailingMarginsIn(Schema):
    """Margins for one sailing, replacing the season's defaults. Needs the `pricing.override_margin` permission."""
    margin_b2b: Margin
    margin_b2c: Margin


class SailingMarginsOut(Schema):
    sailing_id: uuid.UUID
    margin_b2b: Decimal
    margin_b2c: Decimal
    overridden: bool = Field(description='False when these are the season\'s defaults')


# -- G3. Drill-down

class CabinPricingOut(CabinCostOut):
    """The drill-down: the cabin's cost (unchanged), plus each step to the final sale and the margins in force."""
    currency: Optional[str] = Field(description='The currency of `sales`')
    sales: List[SalePriceOut] = Field(description='2-pax B2B, 2-pax B2C, single B2B, single B2C; empty when unpriced')
    margins: Optional[SailingMarginsOut] = Field(description='The margins in force; None when unpriced')
    fx: Optional[FXInfoOut] = Field(description='How `sales` were converted; None when unpriced')


# -- G1. Lines, graph and totals

class CustomCostLineOut(Schema):
    custom_cost_id: uuid.UUID
    label: str
    amount: Decimal = Field(description='What it adds to the cabin\'s cost for the occupancy shown')


class PricingLineOut(Schema):
    """One cabin's price on one sailing for one occupancy. Prices are None when the cabin is unpriced."""
    sailing_id: uuid.UUID
    cabin: CabinOut
    status: PricingStatus
    source: Optional[PriceSource] = Field(description='None when the cabin is unpriced')
    currency: Optional[str] = Field(description='The currency of the line\'s amounts')
    base_per_pax: Optional[Decimal]
    single_multiplier: Optional[Decimal]
    custom_costs: List[CustomCostLineOut]
    cos: Optional[Decimal]
    b2b: Optional[ChannelPriceOut]
    b2c: Optional[ChannelPriceOut]
    fx: FXInfoOut = Field(description='How this line was converted, with its one rate')


class GraphCellOut(Schema):
    sailing_id: uuid.UUID
    cabin_id: uuid.UUID
    category_id: uuid.UUID
    deck: Optional[str]
    status: PricingStatus
    currency: Optional[str]
    final_b2b: Optional[Decimal] = Field(description='None when the cabin is unpriced')
    final_b2c: Optional[Decimal] = Field(description='None when the cabin is unpriced')


class PricingGraphOut(Schema):
    coverage: CoverageOut
    cells: List[GraphCellOut]
    fx: FXInfoOut


class PricingTotalsOut(Schema):
    """
    The scope's G5 totals for both occupancies. Unpriced and archived lines are left out of the totals and counted in
    the coverage.
    """
    coverage: CoverageOut
    totals: PriceTotalsOut
    fx: FXInfoOut


# -- H1. List pricing

class ListPricingFilter(DisplayQuery):
    season_id: Optional[uuid.UUID] = None
    ship_id: Optional[List[uuid.UUID]] = None
    departure_from: Optional[date] = None
    departure_to: Optional[date] = None
    nights: Optional[int] = None
    route_id: Optional[uuid.UUID] = None
    category_id: Optional[List[uuid.UUID]] = None
    deck: Optional[str] = None
    status: Optional[List[PricingStatus]] = None
    search: Optional[str] = None


class SailingTotalsOut(Schema):
    sailing_id: uuid.UUID
    departure_date: date
    nights: int
    totals: PriceTotalsOut
    coverage: CoverageOut


class ShipTotalsOut(Schema):
    ship_id: uuid.UUID
    name: str
    totals: PriceTotalsOut
    sailings: List[SailingTotalsOut]


class SeasonTotalsOut(Schema):
    season_id: uuid.UUID
    name: str
    totals: PriceTotalsOut
    ships: List[ShipTotalsOut]


class ListPricingOut(Schema):
    """Totals grouped season → ship → sailing, with overall totals (spec H)."""
    totals: PriceTotalsOut
    seasons: List[SeasonTotalsOut]
    fx: FXInfoOut
