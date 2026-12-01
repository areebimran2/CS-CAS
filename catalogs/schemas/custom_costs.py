from typing import Annotated, Optional

from ninja import ModelSchema, Schema
from ninja.filter_schema import FilterLookup

from catalogs.models import CustomCost
from common.enums import CustomCostAppliesTo, CustomCostMode
from common.schemas import ActiveFilter, NonEmptyStr


class CustomCostIn(Schema):
    key: NonEmptyStr
    label: NonEmptyStr
    mode: CustomCostMode
    applies_to: CustomCostAppliesTo
    is_active: bool = True


class CustomCostFilter(ActiveFilter):
    search: Annotated[Optional[str], FilterLookup(['key__icontains', 'label__icontains'])] = None


class CustomCostOut(ModelSchema):
    mode: CustomCostMode
    applies_to: CustomCostAppliesTo

    class Meta:
        model = CustomCost
        fields = ['id', 'key', 'label', 'is_active']
