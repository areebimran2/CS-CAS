from typing import Annotated, List, Optional

from ninja import ModelSchema, Schema
from ninja.filter_schema import FilterLookup
from pydantic import Field
from pydantic_extra_types.coordinate import Latitude, Longitude

from common.schemas import ArchivedFilter, NonEmptyStr, OptionalStr
from routes.models import Route, RouteLeg

# -- Requests


class RouteLegIn(Schema):
    """A port, as returned by `GET /api/places/{place_id}`."""
    seq: int = Field(description='The leg\'s position; unique within the route')
    place_id: NonEmptyStr
    lat: Latitude
    lng: Longitude
    tz: OptionalStr = None


class RouteIn(Schema):
    name: OptionalStr = None
    notes: OptionalStr = None
    legs: List[RouteLegIn] = Field(min_length=1)


class RouteFilter(ArchivedFilter):
    search: Annotated[Optional[str], FilterLookup('name__icontains')] = None


# -- Responses

class RouteLegOut(ModelSchema):
    class Meta:
        model = RouteLeg
        fields = ['id', 'seq', 'place_id', 'lat', 'lng', 'tz']


class RouteOut(ModelSchema):
    """Read from services.routes.routes_with_leg_count(), which counts the legs in the same query."""
    leg_count: int

    class Meta:
        model = Route
        fields = ['id', 'name', 'notes', 'is_archived']


class RouteDetailOut(ModelSchema):
    legs: List[RouteLegOut]

    class Meta:
        model = Route
        fields = ['id', 'name', 'notes', 'is_archived']

    @staticmethod
    def resolve_legs(obj):
        return obj.routeleg_set.order_by('seq')
