import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, List, Optional

from ninja import FilterSchema, Schema
from ninja.filter_schema import FilterLookup
from pydantic import Field, model_validator

from common.enums import DiscountKind, DiscountStatus, DiscountTargetKind, SalesChannel
from common.exceptions import ValidationFailedError
from common.schemas import Margin, NonEmptyStr

# -- Requests

class DiscountTargetIn(Schema):
    target_kind: DiscountTargetKind
    target_id: uuid.UUID = Field(description='The id of the sailing, cabin category or cabin')


class DiscountIn(Schema):
    name: NonEmptyStr
    kind: DiscountKind
    value: Decimal = Field(gt=0, max_digits=10, decimal_places=4, description='Percent discounts use 0..1: 0.20 is 20%')
    channel: SalesChannel = SalesChannel.BOTH
    starts_at: datetime
    ends_at: datetime
    min_margin_b2b: Margin = Field(default=Decimal('0.05'), description='The margin floor; 0.05 means 5%')
    min_margin_b2c: Margin = Field(default=Decimal('0.10'), description='The margin floor; 0.10 means 10%')
    targets: List[DiscountTargetIn] = Field(min_length=1, description='The most specific target wins: cabin, '
                                                                     'then category, then sailing')

    @model_validator(mode='after')
    def check_ranges(self):
        errors = []
        if self.starts_at is not None and self.ends_at is not None and self.ends_at <= self.starts_at:
            errors.append({'field': 'ends_at', 'message': 'Must be after starts_at'})
        if self.kind == DiscountKind.PERCENT and self.value is not None and self.value > 1:
            errors.append({'field': 'value', 'message': 'Percent discounts use 0..1'})
        if errors:
            raise ValidationFailedError(errors=errors)
        return self


class DiscountFilter(FilterSchema):
    status: Annotated[Optional[List[DiscountStatus]], FilterLookup('status__in')] = None
    channel: Optional[SalesChannel] = None
    search: Annotated[Optional[str], FilterLookup('name__icontains')] = None


# -- Responses

class DiscountTargetOut(Schema):
    target_kind: DiscountTargetKind
    target_id: uuid.UUID


class DiscountOut(Schema):
    id: uuid.UUID
    name: str
    kind: DiscountKind
    value: Decimal
    channel: SalesChannel
    starts_at: datetime
    ends_at: datetime
    min_margin_b2b: Decimal
    min_margin_b2c: Decimal
    status: DiscountStatus
    targets: List[DiscountTargetOut]
