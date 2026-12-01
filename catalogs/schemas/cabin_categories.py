from typing import Annotated, Optional

from ninja import ModelSchema, Schema
from ninja.filter_schema import FilterLookup

from catalogs.models import CabinCategory
from common.schemas import ActiveFilter, NonEmptyStr


class CabinCategoryIn(Schema):
    name: NonEmptyStr
    sort_order: int = 100
    is_active: bool = True


class CabinCategoryFilter(ActiveFilter):
    search: Annotated[Optional[str], FilterLookup('name__icontains')] = None


class CabinCategoryOut(ModelSchema):
    class Meta:
        model = CabinCategory
        fields = ['id', 'name', 'sort_order', 'is_active']
