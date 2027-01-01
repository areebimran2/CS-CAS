import uuid
from typing import List

from django.shortcuts import get_object_or_404
from ninja import File, PatchDict, Path, Query, Router, Status, UploadedFile
from ninja_extra import paginate
from ninja_extra.schemas import NinjaPaginationResponseSchema

from common.access import requires
from common.enums import MapStatus
from ships_cabins.models import CabinMap, CabinMapZone, Ship
from ships_cabins.schemas import (
    CabinMapFilter,
    CabinMapIn,
    CabinMapOut,
    CabinMapSummaryOut,
    CabinZoneIn,
    CabinZoneOut,
    CabinZonesIn,
    DetectedZonesOut,
)
from ships_cabins.services import cabin_maps as service

router = Router(tags=['D2. Cabin Maps'])


def _map(ship_id, map_id) -> CabinMap:
    """The ship's map version. 404 for a map of another ship."""
    return get_object_or_404(CabinMap, id=map_id, ship_id=ship_id)


@router.get('', response=NinjaPaginationResponseSchema[CabinMapSummaryOut])
@requires('ships.view')
@paginate()
def list_cabin_maps(request, filters: Query[CabinMapFilter], ship_id: uuid.UUID = Path(...)):
    """
    Returns the ship's cabin map versions, newest first, without their zones. Filter with `?status=`.
    """
    ship = get_object_or_404(Ship, id=ship_id)
    return filters.filter(ship.cabinmap_set.order_by('-version'))


@router.post('', response=CabinMapOut)
@requires('ships.create')
def create_cabin_map(request, payload: CabinMapIn, ship_id: uuid.UUID = Path(...)):
    """
    Creates a draft for the ship's next map version. The version number is assigned automatically. Upload its deck
    plan next, with `POST /api/ships/{ship_id}/cabin-maps/{map_id}/file`.
    """
    return service.create_cabin_map(get_object_or_404(Ship, id=ship_id), **payload.dict())


@router.get('/active', response=CabinMapOut)
@requires('ships.view')
def get_active_cabin_map(request, ship_id: uuid.UUID = Path(...)):
    """
    Returns the ship's active map with its zones: the deck plan staff click to select a cabin. Colour each zone's cabin
    with `GET /api/sailings/{sailing_id}/availability`. 404 if no map is active.
    """
    return get_object_or_404(CabinMap, ship_id=ship_id, status=MapStatus.ACTIVE)


@router.get('/{map_id}', response=CabinMapOut)
@requires('ships.view')
def get_cabin_map(request, map_id: uuid.UUID, ship_id: uuid.UUID = Path(...)):
    """
    Returns a map version with its zones, e.g. to preview a draft before activating it.
    """
    return _map(ship_id, map_id)


@router.put('/{map_id}', response=CabinMapOut)
@requires('ships.edit')
def update_cabin_map(request, payload: PatchDict[CabinMapIn], map_id: uuid.UUID, ship_id: uuid.UUID = Path(...)):
    """
    Updates a draft map's notes. Maps that aren't drafts respond 409 `MAP_NOT_DRAFT`.
    """
    return service.update_cabin_map(_map(ship_id, map_id), payload)


@router.delete('/{map_id}', response={204: None})
@requires('ships.delete')
def delete_cabin_map(request, map_id: uuid.UUID, ship_id: uuid.UUID = Path(...)):
    """
    Deletes a draft map with its zones. Active and archived maps are kept as history: 409 `MAP_NOT_DRAFT`.
    """
    service.delete_cabin_map(_map(ship_id, map_id))
    return Status(204, None)


@router.post('/{map_id}/file', response=CabinMapOut)
@requires('ships.edit')
def upload_cabin_map_file(request, file: File[UploadedFile], map_id: uuid.UUID, ship_id: uuid.UUID = Path(...)):
    """
    Uploads the draft map's deck plan: an SVG (its cabins can be detected) or a JPG/PNG to draw zones on, judged by
    its content, not its name. Scripts and links are removed from an SVG. It replaces any earlier plan, and clears the
    zones, whose points were for the old plan. An SVG's viewBox must start at 0 0. Responds 422 for any other file or
    one that is too large, and 409 `MAP_NOT_DRAFT` for a map that isn't a draft.
    """
    return service.upload_plan(_map(ship_id, map_id), file)


@router.get('/{map_id}/detected-zones', response=DetectedZonesOut)
@requires('ships.edit')
def detect_cabin_zones(request, map_id: uuid.UUID, ship_id: uuid.UUID = Path(...)):
    """
    Finds the cabin-sized shapes in the map's SVG (rectangles, polygons and paths of straight lines) and suggests the
    cabin for each, from its id or `data-cabin`, its group's id, or the text inside it: `cabin-402`, `Cabin 402` and
    `402` all name cabin 402. Also lists the cabins nothing matched, and how many shapes couldn't be read. Nothing is
    saved: review the suggestions, then save them with `PUT /api/ships/{ship_id}/cabin-maps/{map_id}/zones`.
    Responds 422 for a map without an SVG.
    """
    return service.detect_zones(_map(ship_id, map_id))


@router.post('/{map_id}/copy', response=CabinMapOut)
@requires('ships.create')
def copy_cabin_map(request, map_id: uuid.UUID, ship_id: uuid.UUID = Path(...)):
    """
    Creates the ship's next draft from this map, with its plan, zones and notes, so a change to the active map needs
    no redrawing.
    """
    return service.copy_cabin_map(_map(ship_id, map_id))


@router.post('/{map_id}/activate', response=CabinMapOut)
@requires('ships.edit')
def activate_cabin_map(request, map_id: uuid.UUID, ship_id: uuid.UUID = Path(...)):
    """
    Makes this draft the ship's active map. The previously active map, if any, is archived. Cabins without a zone yet
    are listed in `unmapped_cabins`. Responds 422 before a plan is uploaded, and 409 `MAP_NOT_DRAFT` for a map that
    isn't a draft.
    """
    return service.activate_cabin_map(_map(ship_id, map_id))


@router.post('/{map_id}/archive', response=CabinMapOut)
@requires('ships.edit')
def archive_cabin_map(request, map_id: uuid.UUID, ship_id: uuid.UUID = Path(...)):
    """
    Archives a draft or the active map. Archiving the active map leaves the ship without one. An archived map responds
    409 `MAP_NOT_DRAFT`.
    """
    return service.archive_cabin_map(_map(ship_id, map_id))


# -- Zones: the clickable region of the map for each cabin

@router.get('/{map_id}/zones', response=List[CabinZoneOut])
@requires('ships.view')
def list_cabin_zones(request, map_id: uuid.UUID, ship_id: uuid.UUID = Path(...)):
    """
    Returns all of the map's zones, each linked to a cabin, by cabin number.
    """
    return _map(ship_id, map_id).cabinmapzone_set.select_related('cabin').order_by('cabin__number')


@router.put('/{map_id}/zones', response=List[CabinZoneOut])
@requires('ships.edit')
def replace_cabin_zones(request, payload: CabinZonesIn, map_id: uuid.UUID, ship_id: uuid.UUID = Path(...)):
    """
    Replaces all of the draft map's zones. Each links a current cabin of the ship (or one the map already had), once,
    and its points must be within the plan (422, naming the zone). Maps that aren't drafts respond 409 `MAP_NOT_DRAFT`.
    """
    return service.replace_zones(_map(ship_id, map_id), payload.dict()['zones'])


@router.put('/{map_id}/zones/{zone_id}', response=CabinZoneOut)
@requires('ships.edit')
def update_cabin_zone(request, payload: PatchDict[CabinZoneIn], map_id: uuid.UUID, zone_id: uuid.UUID,
                      ship_id: uuid.UUID = Path(...)):
    """
    Updates one zone of a draft map. Only the fields sent are changed: its shape, or the cabin it links to. Maps
    that aren't drafts respond 409 `MAP_NOT_DRAFT`.
    """
    zone = get_object_or_404(CabinMapZone.objects.select_related('map', 'cabin'), id=zone_id, map_id=map_id,
                             map__ship_id=ship_id)
    return service.update_zone(zone, payload)
