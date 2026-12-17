import uuid
from typing import List

from django.shortcuts import get_object_or_404
from ninja import Query, Router, Status
from ninja_extra import paginate
from ninja_extra.schemas import NinjaPaginationResponseSchema

from common.access import requires
from seasons_sailings.models import Sailing
from seasons_sailings.schemas import (
    ProposedSailingOut,
    SailingBulkIn,
    SailingFilter,
    SailingGenerateQuery,
    SailingIn,
    SailingOut,
    ValidateOverlapSailingsOut,
    ValidateOverlapSailingsQuery,
)
from seasons_sailings.services import sailings as service

router = Router(tags=['F2. Sailings'])

# Sailings are returned with their season, which ends_after_season compares against.
SAILINGS = Sailing.objects.select_related('season')


@router.get('', response=NinjaPaginationResponseSchema[SailingOut])
@requires('sailings.view')
@paginate()
def list_sailings(request, filters: Query[SailingFilter]):
    """
    Returns sailings by departure date, then ship name. By default only current sailings; `?archived=true` lists
    archived ones and `?archived=all` both. Filter by `?season_id=`, `?ship_id=` (repeatable), `?route_id=`,
    `?nights=`, and a departure range with `?departure_from=` and `?departure_to=` (`?departure_from=<today>` lists
    the upcoming sailings).
    """
    return filters.filter(SAILINGS.order_by('departure_date', 'ship__name'))


@router.post('', response=SailingOut)
@requires('sailings.create')
def create_sailing(request, payload: SailingIn):
    """
    Creates a sailing: a departure date and number of nights for a ship in a season. The season, ship, and route must
    be current, the ship assigned to the season, and the departure within the season (422). A ship can't have
    overlapping sailings (409 `SAILING_OVERLAP`). Ending after the season is allowed, and flagged with
    `ends_after_season`.
    """
    return service.create_sailing(**payload.dict())


@router.post('/bulk', response=List[SailingOut])
@requires('sailings.create')
def create_sailings(request, payload: SailingBulkIn):
    """
    Creates up to 500 sailings at once, or none: if any is invalid, nothing is saved and every problem is listed with
    its row, e.g. `sailings[3].departure_date`, overlaps with saved sailings and with other rows included (422).
    """
    return service.create_sailings(payload.dict()['sailings'])


@router.get('/generate', response=List[ProposedSailingOut])
@requires('sailings.view')
def generate_sailings(request, query: Query[SailingGenerateQuery]):
    """
    Proposes repeating sailings from a recurrence rule, without saving them: one departure on each date of the rule
    from `first_departure` until the season ends, with the routes given in turn. Each comes with what would stop it
    from being saved. Remove the weeks the ship doesn't operate, then send the rest to `POST /api/sailings/bulk`.
    """
    return service.generate_sailings(season_id=query.season_id, ship_id=query.ship_id,
                                     first_departure=query.first_departure, nights=query.nights, rrule=query.rrule,
                                     route_ids=query.route_id)


@router.get('/validate-overlap', response=ValidateOverlapSailingsOut)
@requires('sailings.view')
def validate_sailing_overlap(request, query: Query[ValidateOverlapSailingsQuery]):
    """
    Checks a proposed sailing before saving: the ship's sailings it overlaps, whether it departs outside the season,
    whether the ship is assigned to the season, and whether it ends after the season (a warning only).
    """
    return service.validate_sailing(**query.dict())


@router.get('/{sailing_id}', response=SailingOut)
@requires('sailings.view')
def get_sailing(request, sailing_id: uuid.UUID):
    """
    Returns a sailing.
    """
    return get_object_or_404(SAILINGS, id=sailing_id)


@router.put('/{sailing_id}', response=SailingOut)
@requires('sailings.edit')
def replace_sailing(request, payload: SailingIn, sailing_id: uuid.UUID):
    """
    Replaces a sailing's season, ship, route, departure date, and nights, under the same rules as creating one. Once
    anything refers to the sailing (pricing, discounts, holds, or bookings) its season and ship can't change, and
    while it has active holds or bookings its dates can't change (409 `IN_USE`). The route can always change.
    """
    sailing = get_object_or_404(Sailing, id=sailing_id)
    return service.replace_sailing(sailing, **payload.dict())


@router.post('/{sailing_id}/archive', response=SailingOut)
@requires('sailings.edit')
def archive_sailing(request, sailing_id: uuid.UUID):
    """
    Archives a sailing, which hides it from the default sailing list and from pricing and selling. Its pricing, holds,
    and bookings are kept.
    """
    sailing = get_object_or_404(SAILINGS, id=sailing_id)
    return service.set_sailing_archived(sailing, True)


@router.post('/{sailing_id}/unarchive', response=SailingOut)
@requires('sailings.edit')
def unarchive_sailing(request, sailing_id: uuid.UUID):
    """
    Restores an archived sailing.
    """
    sailing = get_object_or_404(SAILINGS, id=sailing_id)
    return service.set_sailing_archived(sailing, False)


@router.delete('/{sailing_id}', response={204: None})
@requires('sailings.delete')
def delete_sailing(request, sailing_id: uuid.UUID):
    """
    Deletes a sailing that nothing refers to: no pricing, discounts, holds, or bookings. Otherwise responds 409
    `IN_USE`; archive it instead.
    """
    sailing = get_object_or_404(Sailing, id=sailing_id)
    service.delete_sailing(sailing)
    return Status(204, None)
