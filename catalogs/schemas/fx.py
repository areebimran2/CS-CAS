from datetime import datetime
from decimal import Decimal
from typing import List, Optional

from ninja import FilterSchema, ModelSchema, Schema
from pydantic import Field
from pydantic_extra_types.currency_code import Currency

from catalogs.models import ExchangeRatesManual, FXRatesCache
from common.enums import FXProviderStatus

# -- Manual rates

class ManualRateIn(Schema):
    base: Currency
    quote: Currency
    rate: Decimal = Field(gt=0, max_digits=18, decimal_places=8)


class ManualRatesIn(Schema):
    rates: List[ManualRateIn] = Field(min_length=1)


class ManualRateFilter(FilterSchema):
    base: Optional[Currency] = None
    quote: Optional[Currency] = None


class ManualRateOut(ModelSchema):
    class Meta:
        model = ExchangeRatesManual
        fields = ['base', 'quote', 'rate', 'updated_at']


# -- Live rates (XE)

class RefreshLiveRatesIn(Schema):
    base: Currency
    quotes: List[Currency] = Field(min_length=1)


class LiveRateOut(ModelSchema):
    is_stale: bool

    class Meta:
        model = FXRatesCache
        fields = ['quote', 'rate', 'fetched_at']


class LiveRatesOut(ModelSchema):
    quotes: List[LiveRateOut]

    class Meta:
        model = FXRatesCache
        fields = ['provider', 'base']


class FXStatusOut(Schema):
    provider: str
    last_refresh_at: Optional[datetime] = Field(description='None until rates are first fetched')
    stale_after_hours: int
    status: FXProviderStatus
