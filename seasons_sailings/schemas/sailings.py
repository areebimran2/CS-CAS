import uuid
from datetime import date
from typing import Annotated, List, Optional

from ninja import ModelSchema, Schema
from ninja.filter_schema import FilterLookup
from pydantic import Field

from common.schemas import ArchivedFilter, NonEmptyStr
from seasons_sailings.models import Sailing

Nights = Annotated[int, Field(gt=0, description='The ship can\'t have another sailing on these nights')]

# -- Requests


class SailingIn(Schema):
    season_id: uuid.UUID
    ship_id: uuid.UUID = Field(description='A ship assigned to the season')
    route_id: Optional[uuid.UUID] = None
    departure_date: date = Field(description='Within the season. Ending after the season is allowed')
    nights: Nights


class SailingBulkIn(Schema):
    sailings: List[SailingIn] = Field(min_length=1, max_length=500)


class SailingFilter(ArchivedFilter):
    season_id: Optional[uuid.UUID] = None
    ship_id: Annotated[Optional[List[uuid.UUID]], FilterLookup('ship_id__in')] = None
    route_id: Optional[uuid.UUID] = None
    departure_from: Annotated[Optional[date], FilterLookup('departure_date__gte')] = None
    departure_to: Annotated[Optional[date], FilterLookup('departure_date__lte')] = None
    nights: Optional[int] = None


class ValidateOverlapSailingsQuery(Schema):
    season_id: uuid.UUID
    ship_id: uuid.UUID
    departure_date: date
    nights: Nights
    exclude_sailing_id: Optional[uuid.UUID] = Field(default=None, description='The sailing being edited')


class SailingGenerateQuery(Schema):
    season_id: uuid.UUID
    ship_id: uuid.UUID
    first_departure: date
    nights: Nights
    rrule: NonEmptyStr = Field(default='FREQ=WEEKLY', description=(
        'An RFC 5545 recurrence rule, e.g. FREQ=WEEKLY or FREQ=WEEKLY;INTERVAL=2. Without UNTIL or COUNT, it repeats '
        'until the season ends'))
    route_id: List[uuid.UUID] = Field(default=[], description=(
        'Repeatable. The routes are given to the sailings in turn, so two routes alternate week by week'))


# -- Responses

class SailingOut(ModelSchema):
    season_id: uuid.UUID
    ship_id: uuid.UUID
    route_id: Optional[uuid.UUID]
    end_date: date = Field(description='The day the ship returns: the departure date plus the nights')
    ends_after_season: bool = Field(description='A warning only (spec F2): it returns after the season ends')

    class Meta:
        model = Sailing
        fields = ['id', 'departure_date', 'nights', 'is_archived']


class OverlapSailingOut(ModelSchema):
    overlap_start: date = Field(description='The first night both sailings share')
    overlap_end: date = Field(description='The last night both sailings share')

    class Meta:
        model = Sailing
        fields = ['id', 'departure_date', 'nights']


class ValidateOverlapSailingsOut(Schema):
    is_valid: bool = Field(description='Nothing stops the sailing from being saved')
    overlaps: List[OverlapSailingOut]
    departs_outside_season: bool
    ship_not_in_season: bool
    ends_after_season: bool = Field(description='A warning only: the sailing can still be saved')


class SailingProblemOut(Schema):
    field: str
    message: str


class ProposedSailingOut(Schema):
    """A generated sailing, not yet saved. Its first five fields are what POST /api/sailings/bulk takes."""
    season_id: uuid.UUID
    ship_id: uuid.UUID
    route_id: Optional[uuid.UUID]
    departure_date: date
    nights: int
    end_date: date
    ends_after_season: bool
    problems: List[SailingProblemOut] = Field(description='What would stop it from being saved, e.g. an overlap')
