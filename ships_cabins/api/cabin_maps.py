import uuid
from typing import List

from ninja import File, PatchDict, Path, Query, Router, UploadedFile
from ninja_extra import paginate
from ninja_extra.schemas import NinjaPaginationResponseSchema

from common.access import requires
from ships_cabins.schemas import (
    CabinMapFilter,
    CabinMapIn,
    CabinMapOut,
    CabinZoneIn,
    CabinZoneOut,
    CabinZonesIn,
    DetectedZoneOut,
)

router = Router(tags=['D2. Cabin Maps'])


@router.get('', response=NinjaPaginationResponseSchema[CabinMapOut])
@requires('ships.view')
@paginate()
def list_cabin_maps(request, filters: Query[CabinMapFilter], ship_id: uuid.UUID = Path(...)):
    """
    Returns the ship's cabin map versions, newest first. Filter with `?status=`.
    """


@router.post('', response=CabinMapOut)
@requires('ships.create')
def create_cabin_map(request, payload: CabinMapIn, ship_id: uuid.UUID = Path(...)):
    """
    Creates a draft for the ship's next map version. The version number is assigned automatically.
    """


@router.get('/active', response=CabinMapOut)
@requires('ships.view')
def get_active_cabin_map(request, ship_id: uuid.UUID = Path(...)):
    """
    Returns the ship's active map with its zones: the deck plan staff click to select a cabin. 404 if no map is active.
    """


@router.get('/{map_id}', response=CabinMapOut)
@requires('ships.view')
def get_cabin_map(request, map_id: uuid.UUID, ship_id: uuid.UUID = Path(...)):
    """
    Returns a map version with its zones, e.g. to preview a draft before activating it.
    """


@router.put('/{map_id}', response=CabinMapOut)
@requires('ships.edit')
def update_cabin_map(request, payload: PatchDict[CabinMapIn], map_id: uuid.UUID, ship_id: uuid.UUID = Path(...)):
    """
    Updates a draft map. Only the fields sent are changed. Maps that aren't drafts respond 409 `MAP_NOT_DRAFT`.
    """


@router.delete('/{map_id}', response={204: None})
@requires('ships.delete')
def delete_cabin_map(request, map_id: uuid.UUID, ship_id: uuid.UUID = Path(...)):
    """
    Deletes a draft map. Active and archived maps are kept as history: 409 `MAP_NOT_DRAFT`.
    """


@router.post('/{map_id}/file', response=CabinMapOut)
@requires('ships.edit')
def upload_cabin_map_file(request, file: File[UploadedFile], map_id: uuid.UUID, ship_id: uuid.UUID = Path(...)):
    """
    Uploads the draft map's deck plan: an SVG (its regions can be auto-detected) or a JPG/PNG to draw zones on.
    Replaces any earlier file. Maps that aren't drafts respond 409 `MAP_NOT_DRAFT`.
    """


@router.get('/{map_id}/detected-zones', response=List[DetectedZoneOut])
@requires('ships.edit')
def detect_cabin_zones(request, map_id: uuid.UUID, ship_id: uuid.UUID = Path(...)):
    """
    Finds the cabin regions in the map's SVG and suggests the cabin for each, matching labels to cabin numbers.
    Nothing is saved: review the suggestions, then save them with `PUT .../zones`.
    """


@router.post('/{map_id}/activate', response=CabinMapOut)
@requires('ships.edit')
def activate_cabin_map(request, map_id: uuid.UUID, ship_id: uuid.UUID = Path(...)):
    """
    Makes this draft the ship's active map. The previously active map, if any, is archived. Maps that aren't drafts
    respond 409 `MAP_NOT_DRAFT`.
    """


@router.post('/{map_id}/archive', response=CabinMapOut)
@requires('ships.edit')
def archive_cabin_map(request, map_id: uuid.UUID, ship_id: uuid.UUID = Path(...)):
    """
    Archives a map version. Archiving the active map leaves the ship without one.
    """


# -- Zones: the clickable region of the map for each cabin

@router.get('/{map_id}/zones', response=List[CabinZoneOut])
@requires('ships.view')
def list_cabin_zones(request, map_id: uuid.UUID, ship_id: uuid.UUID = Path(...)):
    """
    Returns all of the map's zones, each linked to a cabin.
    """


@router.put('/{map_id}/zones', response=List[CabinZoneOut])
@requires('ships.edit')
def replace_cabin_zones(request, payload: CabinZonesIn, map_id: uuid.UUID, ship_id: uuid.UUID = Path(...)):
    """
    Replaces all of the draft map's zones. A cabin can appear only once per map. Maps that aren't drafts respond
    409 `MAP_NOT_DRAFT`.
    """


@router.put('/{map_id}/zones/{zone_id}', response=CabinZoneOut)
@requires('ships.edit')
def update_cabin_zone(request, payload: PatchDict[CabinZoneIn], map_id: uuid.UUID, zone_id: uuid.UUID,
                      ship_id: uuid.UUID = Path(...)):
    """
    Updates one zone of a draft map. Only the fields sent are changed: its shape, or the cabin it links to. Maps
    that aren't drafts respond 409 `MAP_NOT_DRAFT`.
    """
