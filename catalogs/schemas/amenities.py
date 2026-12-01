from typing import Annotated, Optional

from ninja import ModelSchema, Schema
from ninja.filter_schema import FilterLookup

from catalogs.models import Amenity
from common.schemas import ActiveFilter, NonEmptyStr


class AmenityIn(Schema):
    name: NonEmptyStr
    is_active: bool = True


class AmenityFilter(ActiveFilter):
    search: Annotated[Optional[str], FilterLookup('name__icontains')] = None


class AmenityOut(ModelSchema):
    class Meta:
        model = Amenity
        fields = ['id', 'name', 'is_active']
