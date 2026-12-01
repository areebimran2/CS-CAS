from decimal import Decimal
from typing import Annotated, Any, Dict, List, Literal, Optional

from django.db.models import Q
from ninja import FilterSchema, Schema
from pydantic import BeforeValidator, Field, StringConstraints
from pydantic_extra_types.currency_code import Currency


class ErrorModel(Schema):
    """The Problem+JSON body of every error response (spec2 section 13)."""
    type: str
    title: str
    status: int
    detail: Optional[str] = None
    instance: Optional[str] = None
    errors: Optional[List[Dict[str, Any]]] = None


# -- Reusable field types for request schemas

NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
"""Text with surrounding spaces removed, which must not be empty."""


def _blank_to_none(value):
    return (value.strip() or None) if isinstance(value, str) else value


OptionalStr = Annotated[Optional[str], BeforeValidator(_blank_to_none)]
"""Optional text with surrounding spaces removed. Blank text becomes null."""

Margin = Annotated[Decimal, Field(ge=0, max_digits=6, decimal_places=4, description='0.15 means 15%')]
"""A margin or margin floor, as a fraction of the cost of sale."""


# -- Shared request and response schemas

class Money(Schema):
    """An amount in one currency. Amounts are calculated to 4 decimal places and shown to 2."""
    amount: Decimal = Field(max_digits=14, decimal_places=4)
    currency: Currency


class MessageOut(Schema):
    message: str


class ReasonIn(Schema):
    """An optional free-text reason, recorded with actions such as suspending a user or requesting a release."""
    reason: OptionalStr = None


# -- List filters

class ArchivedFilter(FilterSchema):
    """
    Base for the list filters of records that can be archived. `?archived=false` (the default) lists current records,
    `true` lists archived ones, and `all` lists both.
    """
    archived: Literal['false', 'true', 'all'] = 'false'

    def filter_archived(self, value):
        return {'false': Q(is_archived=False), 'true': Q(is_archived=True), 'all': Q()}[value]


class ActiveFilter(FilterSchema):
    """
    Base for the list filters of catalogue records that are deactivated rather than archived. `?active=true` (the
    default) lists active records, `false` lists inactive ones, and `all` lists both.
    """
    active: Literal['true', 'false', 'all'] = 'true'

    def filter_active(self, value):
        return {'true': Q(is_active=True), 'false': Q(is_active=False), 'all': Q()}[value]
