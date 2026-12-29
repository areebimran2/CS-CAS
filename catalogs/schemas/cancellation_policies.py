from datetime import date
from decimal import Decimal
from typing import Annotated, List, Optional

from ninja import ModelSchema, Schema
from ninja.filter_schema import FilterLookup
from pydantic import Field, model_validator
from pydantic_extra_types.currency_code import Currency

from catalogs.models import CancellationPolicy, CancellationPolicyTier
from common.enums import CancellationChargeType
from common.exceptions import ValidationFailedError
from common.schemas import ActiveFilter, Money, NonEmptyStr

PERCENT_CHARGE_TYPES = {CancellationChargeType.PERCENT_TOTAL, CancellationChargeType.PERCENT_COS}


class CancellationPolicyTierIn(Schema):
    min_days: int = Field(ge=0, description='Days before departure, inclusive')
    max_days: int = Field(ge=0, description='Inclusive')
    charge_type: CancellationChargeType
    value: Decimal = Field(ge=0, max_digits=10, decimal_places=4, description='Percent charge types use 0..1')


class CancellationPolicyTierOut(ModelSchema):
    charge_type: CancellationChargeType

    class Meta:
        model = CancellationPolicyTier
        fields = '__all__'
        exclude = ['policy', 'charge_type']


class CancellationPolicyIn(Schema):
    name: NonEmptyStr
    non_refundable: bool = Field(default=False, description='Non-refundable services are charged before the tier')
    is_active: bool = Field(default=True, description='Only active policies can be chosen for new bookings')
    tiers: List[CancellationPolicyTierIn] = Field(
        min_length=1, description='Together they cover every day from 0 up, without gaps or overlaps (fields.html C6)')

    @model_validator(mode='after')
    def check_tiers(self):
        errors = []
        for index, tier in enumerate(self.tiers):
            if tier.min_days > tier.max_days:
                errors.append({'field': f'tiers[{index}].max_days', 'message': 'Must be at least min_days'})
            if tier.charge_type in PERCENT_CHARGE_TYPES and tier.value > 1:
                errors.append({'field': f'tiers[{index}].value', 'message': 'Percent charge types use 0..1'})

        expected_start = 0
        for index, tier in sorted(enumerate(self.tiers), key=lambda item: item[1].min_days):
            if tier.min_days < expected_start:
                errors.append({'field': f'tiers[{index}].min_days', 'message': 'Overlaps another tier'})
            elif tier.min_days > expected_start:
                errors.append({'field': f'tiers[{index}].min_days',
                               'message': f'Leaves days {expected_start}-{tier.min_days - 1} without a tier'})
            expected_start = max(expected_start, tier.max_days + 1)

        if errors:
            raise ValidationFailedError(errors=errors)
        return self


class CancellationPolicyFilter(ActiveFilter):
    search: Annotated[Optional[str], FilterLookup('name__icontains')] = None


class CancellationPolicyOut(ModelSchema):
    tiers: List[CancellationPolicyTierOut]

    class Meta:
        model = CancellationPolicy
        fields = '__all__'
        exclude = ['created_at']

    @staticmethod
    def resolve_tiers(obj):
        return obj.cancellationpolicytier_set.order_by('min_days')


class CancellationChargeQuoteQuery(Schema):
    """A booking that doesn't exist yet: its departure, total sale price and cost of sale, in one currency."""
    departure_date: date
    today: date = Field(description='The day the cancellation would happen')
    currency: Currency
    total: Decimal = Field(ge=0, max_digits=14, decimal_places=4)
    cos: Decimal = Field(ge=0, max_digits=14, decimal_places=4, description='Cost of sale')
    services: Decimal = Field(default=Decimal(0), ge=0, max_digits=14, decimal_places=4, description=(
        'The booking\'s custom costs, charged in full when the policy has non-refundable services'))


class CancellationChargeQuoteOut(Schema):
    days_out: int
    tier: CancellationPolicyTierOut
    charge: Money
