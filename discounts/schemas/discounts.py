import uuid
from datetime import datetime
from decimal import Decimal
from functools import reduce
from operator import or_
from typing import Annotated, List, Optional

from django.db.models import Q
from django.utils import timezone
from ninja import FilterSchema, Schema
from ninja.filter_schema import FilterLookup
from pydantic import Field, field_validator, model_validator
from pydantic_extra_types.currency_code import Currency

from common.enums import DiscountKind, DiscountStatus, SalesChannel
from common.exceptions import ValidationFailedError
from common.schemas import Margin, NonEmptyStr
from discounts.models import status_is
from pricing.models import DEFAULT_FLOORS

# -- Requests


class DiscountScopeIn(Schema):
    """
    The cabins a discount covers (fields.html J: Sailing(s) / Category(ies) / Cabin(s)). Each list given narrows it:
    a cabin must match every one. All Premium cabins on one sailing is one sailing and one category; a category alone
    covers it on every sailing.
    """
    sailing_ids: List[uuid.UUID] = []
    category_ids: List[uuid.UUID] = []
    cabin_ids: List[uuid.UUID] = []

    @model_validator(mode='after')
    def check_not_empty(self):
        if not (self.sailing_ids or self.category_ids or self.cabin_ids):
            raise ValidationFailedError(errors=[{'field': 'scope', 'message': 'Choose sailings, categories or cabins'}])
        return self


class DiscountIn(Schema):
    name: NonEmptyStr
    kind: DiscountKind
    value: Decimal = Field(gt=0, max_digits=10, decimal_places=4, description=(
        'Percent discounts use 0..1: 0.20 is 20%. A fixed discount is an amount in `currency`'))
    currency: Optional[Currency] = Field(default=None, description=(
        'Fixed discounts only: they apply to prices in this currency'))
    channel: SalesChannel = SalesChannel.BOTH
    starts_at: datetime = Field(description='May be now or earlier, to start at once')
    ends_at: datetime = Field(description='After starts_at, and in the future')
    min_margin_b2b: Margin = Field(default=DEFAULT_FLOORS[SalesChannel.B2B], description='The B2B margin floor')
    min_margin_b2c: Margin = Field(default=DEFAULT_FLOORS[SalesChannel.B2C], description='The B2C margin floor')
    scope: DiscountScopeIn

    @field_validator('starts_at', 'ends_at')
    @classmethod
    def to_the_second(cls, moment):
        """Discount times are kept to the second, so a client can send back exactly the times it was given."""
        return moment.replace(microsecond=0)

    @model_validator(mode='after')
    def check_terms(self):
        errors = []
        if self.ends_at <= self.starts_at:
            errors.append({'field': 'ends_at', 'message': 'Must be after starts_at'})
        if self.kind == DiscountKind.PERCENT and self.value > 1:
            errors.append({'field': 'value', 'message': 'Percent discounts use 0..1'})
        if self.kind == DiscountKind.FIXED and self.currency is None:
            errors.append({'field': 'currency', 'message': 'A fixed discount needs a currency'})
        if self.kind == DiscountKind.PERCENT and self.currency is not None:
            errors.append({'field': 'currency', 'message': 'A percent discount has no currency'})
        if errors:
            raise ValidationFailedError(errors=errors)
        return self


class DiscountFilter(FilterSchema):
    status: Optional[List[DiscountStatus]] = Field(default=None, description=(
        'Repeatable. As reported: a discount inside its window is active, and one past it ended'))
    channel: Optional[SalesChannel] = None
    search: Annotated[Optional[str], FilterLookup('name__icontains')] = None

    def filter_status(self, value):
        """Match the status each discount reports (Discount.current_status), not only the one stored."""
        if not value:
            return Q()
        now = timezone.now()
        return reduce(or_, (status_is(status, now) for status in value))


# -- Responses

class DiscountScopeOut(Schema):
    sailing_ids: List[uuid.UUID]
    category_ids: List[uuid.UUID]
    cabin_ids: List[uuid.UUID]


class DiscountOut(Schema):
    id: uuid.UUID
    name: str
    kind: DiscountKind
    value: Decimal
    currency: Optional[str]
    channel: SalesChannel
    starts_at: datetime = Field(description='When it started, once activated early')
    ends_at: datetime = Field(description='When it ended, once deactivated early')
    min_margin_b2b: Decimal
    min_margin_b2c: Decimal
    status: DiscountStatus = Field(description='As the window gives it, before the minute-by-minute sweep records it')
    scope: DiscountScopeOut
    created_by_id: Optional[uuid.UUID]
    created_at: datetime

    @staticmethod
    def resolve_status(discount):
        return discount.current_status
