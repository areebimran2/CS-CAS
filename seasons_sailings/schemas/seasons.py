import uuid
from datetime import date
from typing import Annotated, List, Optional

from django.db.models import Q
from ninja import ModelSchema, Schema
from ninja.filter_schema import FilterLookup
from pydantic import Field, model_validator

from common.exceptions import ValidationFailedError
from common.schemas import ArchivedFilter, Margin, NonEmptyStr
from seasons_sailings.models import Season

# -- Requests


class DateRangeIn(Schema):
    start_date: date
    end_date: date = Field(description='Inclusive')

    @model_validator(mode='after')
    def end_not_before_start(self):
        if self.start_date is not None and self.end_date is not None and self.end_date < self.start_date:
            raise ValidationFailedError(errors=[{'field': 'end_date', 'message': 'Must not be before start_date'}])
        return self


class SeasonIn(DateRangeIn):
    """Seasons may not overlap (409 `SEASON_OVERLAP`)."""
    name: NonEmptyStr
    default_margin_b2b: Margin
    default_margin_b2c: Margin
    ship_ids: List[uuid.UUID] = Field(default=[], description='The ships that operate in the season')


class SeasonFilter(ArchivedFilter):
    search: Annotated[Optional[str], FilterLookup('name__icontains')] = None
    ship_id: Annotated[Optional[uuid.UUID], FilterLookup('ships__id')] = Field(
        default=None, description='Seasons the ship operates in')
    contains_date: Optional[date] = Field(default=None, description='The season this date falls in')

    def filter_contains_date(self, value):
        return Q(start_date__lte=value, end_date__gte=value) if value else Q()


class ValidateOverlapSeasonsQuery(DateRangeIn):
    exclude_season_id: Optional[uuid.UUID] = Field(default=None, description='The season being edited')


# -- Responses

class SeasonOut(ModelSchema):
    ship_ids: List[uuid.UUID]

    class Meta:
        model = Season
        fields = ['id', 'name', 'start_date', 'end_date', 'default_margin_b2b', 'default_margin_b2c', 'is_archived']

    @staticmethod
    def resolve_ship_ids(season):
        return [row.ship_id for row in season.seasonship_set.all()]


class OverlapSeasonOut(ModelSchema):
    overlap_start: date = Field(description='The first day both seasons share')
    overlap_end: date = Field(description='The last day both seasons share')

    class Meta:
        model = Season
        fields = ['id', 'name', 'start_date', 'end_date']


class ValidateOverlapSeasonsOut(Schema):
    is_valid: bool
    overlaps: List[OverlapSeasonOut]
