import uuid
from datetime import date
from typing import List, Literal, Optional, Union

from ninja import Schema
from pydantic import Field
from pydantic_extra_types.currency_code import Currency

from common.enums import (
    BookingStatus,
    DiscountStatus,
    ExportDetail,
    FileFormat,
    FXMode,
    HoldStatus,
    Occupancy,
    PricingStatus,
    SalesChannel,
)


class ExportFilter(Schema):
    """
    The file to produce and the records it covers (fields.html K2: "Scope Filters ... Season / Ship / Date / etc.").
    Filters that don't apply to the module are ignored. For `pricing` these are the list pricing filters.
    """
    format: FileFormat = FileFormat.CSV
    detail: ExportDetail = ExportDetail.SUMMARY
    season_id: Optional[uuid.UUID] = None
    ship_id: Optional[List[uuid.UUID]] = None
    sailing_id: Optional[List[uuid.UUID]] = None
    route_id: Optional[uuid.UUID] = None
    category_id: Optional[List[uuid.UUID]] = None
    deck: Optional[str] = None
    departure_from: Optional[date] = None
    departure_to: Optional[date] = None
    nights: Optional[int] = None
    status: Optional[List[Union[PricingStatus, HoldStatus, BookingStatus, DiscountStatus]]] = Field(
        default=None, description='The module\'s own statuses: pricing, hold, booking or discount')
    channel: Optional[SalesChannel] = None
    user_id: Optional[uuid.UUID] = Field(default=None, description='The seller, for holds and bookings')
    uc_ref: Optional[str] = None
    search: Optional[str] = None
    archived: Literal['false', 'true', 'all'] = Field(default='false', description='As in the list endpoints')
    fx_mode: FXMode = FXMode.MANUAL
    occupancy: Occupancy = Occupancy.TWO_PAX
    display_currency: Optional[Currency] = None
