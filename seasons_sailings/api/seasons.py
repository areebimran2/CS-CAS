import uuid

from django.shortcuts import get_object_or_404
from ninja import Query, Router, Status
from ninja_extra import paginate
from ninja_extra.schemas import NinjaPaginationResponseSchema

from common.access import requires
from seasons_sailings.models import Season
from seasons_sailings.schemas import (
    SeasonFilter,
    SeasonIn,
    SeasonOut,
    ValidateOverlapSeasonsOut,
    ValidateOverlapSeasonsQuery,
)
from seasons_sailings.services import seasons as service

router = Router(tags=['F1. Seasons'])


@router.get('', response=NinjaPaginationResponseSchema[SeasonOut])
@requires('seasons.view')
@paginate()
def list_seasons(request, filters: Query[SeasonFilter]):
    """
    Returns the seasons by start date. By default only current seasons; `?archived=true` lists archived ones and
    `?archived=all` both. `?search=` matches the name, `?ship_id=` gives the seasons a ship operates in, and
    `?contains_date=` the season a date falls in.
    """
    return filters.filter(Season.objects.order_by('start_date')).prefetch_related('ships')


@router.post('', response=SeasonOut)
@requires('seasons.create')
def create_season(request, payload: SeasonIn):
    """
    Creates a season with the ships that operate in it, which must be current. Seasons may not overlap, archived ones
    included (409 `SEASON_OVERLAP`, naming the season it clashes with).
    """
    return service.create_season(**payload.dict())


@router.get('/validate-overlap', response=ValidateOverlapSeasonsOut)
@requires('seasons.view')
def validate_season_overlap(request, query: Query[ValidateOverlapSeasonsQuery]):
    """
    Checks whether proposed dates overlap another season, so the form can warn before saving.
    """
    return service.validate_season(**query.dict())


@router.get('/{season_id}', response=SeasonOut)
@requires('seasons.view')
def get_season(request, season_id: uuid.UUID):
    """
    Returns a season with the ids of its ships.
    """
    return get_object_or_404(Season.objects.prefetch_related('ships'), id=season_id)


@router.put('/{season_id}', response=SeasonOut)
@requires('seasons.edit')
def replace_season(request, payload: SeasonIn, season_id: uuid.UUID):
    """
    Replaces a season's name, dates, default margins and ships. Seasons may not overlap (409 `SEASON_OVERLAP`). Its
    sailings must still depart within the new dates (422), and ships that have sailings in it can't be removed (409
    `IN_USE`). New ships must be current; ships already in the season stay even if they've been archived since.
    """
    season = get_object_or_404(Season, id=season_id)
    return service.replace_season(season, **payload.dict())


@router.post('/{season_id}/archive', response=SeasonOut)
@requires('seasons.edit')
def archive_season(request, season_id: uuid.UUID):
    """
    Archives a season, which hides it from the default season list and stops new sailings being added to it. Its
    sailings and pricing are kept.
    """
    season = get_object_or_404(Season, id=season_id)
    return service.set_season_archived(season, True)


@router.post('/{season_id}/unarchive', response=SeasonOut)
@requires('seasons.edit')
def unarchive_season(request, season_id: uuid.UUID):
    """
    Restores an archived season.
    """
    season = get_object_or_404(Season, id=season_id)
    return service.set_season_archived(season, False)


@router.delete('/{season_id}', response={204: None})
@requires('seasons.delete')
def delete_season(request, season_id: uuid.UUID):
    """
    Deletes a season that nothing refers to: no sailings or pricing. Otherwise responds 409 `IN_USE`; archive it
    instead.
    """
    season = get_object_or_404(Season, id=season_id)
    service.delete_season(season)
    return Status(204, None)
