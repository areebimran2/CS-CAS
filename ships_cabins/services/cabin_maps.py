"""
Cabin maps (spec D2): versions of a ship's deck plan, each with a zone for every cabin it shows.

A draft is edited: its plan uploaded (an SVG, or a JPG/PNG to draw on), its zones drawn or detected and linked to
cabins. Activating it archives the ship's active map, so a ship has at most one; active and archived maps are kept as
history. A zone is a polygon in the plan's own coordinates (its viewBox or pixels): {"points": [[x, y], ...]}.

Creating and activating lock the ship, so version numbers and the active map are settled one at a time.
"""
import re

from django.conf import settings
from django.db import transaction
from django.db.models import Max, Q

from common.enums import MapStatus
from common.exceptions import CabinMapNotDraftError, ValidationFailedError
from common.services import update_instance
from common.storage import delete_file, read_file, store
from ships_cabins.models import Cabin, CabinMap, CabinMapZone, Ship
from ships_cabins.services import deck_plans


@transaction.atomic
def create_cabin_map(ship: Ship, **fields) -> CabinMap:
    """A draft for the ship's next map version."""
    ship = _lock(ship)
    return CabinMap.objects.create(ship=ship, version=_next_version(ship), **fields)


@transaction.atomic
def copy_cabin_map(cabin_map: CabinMap) -> CabinMap:
    """The ship's next draft, starting from this map's plan, zones and notes, so a small change needs no redrawing."""
    ship = _lock(cabin_map.ship)
    copy = CabinMap.objects.create(ship=ship, version=_next_version(ship), notes=cabin_map.notes,
                                   svg_url=cabin_map.svg_url, raster_url=cabin_map.raster_url,
                                   width=cabin_map.width, height=cabin_map.height)
    CabinMapZone.objects.bulk_create([CabinMapZone(map=copy, cabin_id=zone.cabin_id, polygon=zone.polygon)
                                      for zone in cabin_map.cabinmapzone_set.all()])
    return copy


@transaction.atomic
def update_cabin_map(cabin_map: CabinMap, changes: dict) -> CabinMap:
    _require_draft(cabin_map)
    return update_instance(cabin_map, changes)


@transaction.atomic
def delete_cabin_map(cabin_map: CabinMap) -> None:
    """Delete a draft and its zones, and its plan once no other map uses it."""
    _require_draft(cabin_map)
    cabin_map.delete()
    _forget_file(cabin_map.svg_url or cabin_map.raster_url)


@transaction.atomic
def upload_plan(cabin_map: CabinMap, file) -> CabinMap:
    """
    Check and store the draft's deck plan, replacing any earlier one. The zones are cleared: their points were for
    the old plan.
    """
    _require_draft(cabin_map)
    if file.size > settings.CABIN_MAP_MAX_BYTES:
        raise ValidationFailedError(errors=[{'field': 'file', 'message': (
            f'The file is larger than {settings.CABIN_MAP_MAX_BYTES // (1024 * 1024)} MB')}])
    plan = deck_plans.read_plan(file.read())
    url = store(plan.content, folder=f'ships/{cabin_map.ship_id}/maps', extension=plan.extension,
                content_type=plan.content_type)

    _forget_file(cabin_map.svg_url or cabin_map.raster_url)
    cabin_map.cabinmapzone_set.all().delete()
    is_svg = plan.kind == deck_plans.SVG
    return update_instance(cabin_map, {'svg_url': url if is_svg else None, 'raster_url': None if is_svg else url,
                                       'width': plan.width, 'height': plan.height})


def detect_zones(cabin_map: CabinMap) -> dict:
    """
    Suggest a zone for each cabin-sized shape in the map's SVG, with the cabin its label names. Nothing is saved: the
    suggestions are reviewed, then saved with replace_zones.
    """
    if not cabin_map.svg_url:
        raise ValidationFailedError(errors=[{'field': 'map_id', 'message': 'Only an SVG plan can be detected'}])
    regions, skipped = deck_plans.find_regions(read_file(cabin_map.svg_url))
    cabins = {_cabin_key(cabin.number): cabin for cabin in _current_cabins(cabin_map)}

    zones, suggested = [], set()
    for region in regions:
        label, cabin = _match(region.labels, cabins, taken=suggested)
        if cabin:
            suggested.add(cabin.id)  # each cabin is suggested once, so the suggestions can be saved as they are
        zones.append({'label': label, 'polygon': {'points': region.points},
                      'suggested_cabin_id': cabin.id if cabin else None})
    unmatched = [cabin for cabin in cabins.values() if cabin.id not in suggested]
    return {'zones': zones, 'unmatched_cabins': unmatched, 'skipped': skipped}


@transaction.atomic
def activate_cabin_map(cabin_map: CabinMap) -> CabinMap:
    """Make a draft the ship's active map, archiving the one active until now."""
    _lock(cabin_map.ship)
    _require_draft(cabin_map)
    _require_plan(cabin_map)
    CabinMap.objects.filter(ship_id=cabin_map.ship_id, status=MapStatus.ACTIVE).update(status=MapStatus.ARCHIVED)
    return update_instance(cabin_map, {'status': MapStatus.ACTIVE})


@transaction.atomic
def archive_cabin_map(cabin_map: CabinMap) -> CabinMap:
    """Archive a draft or the active map. Archiving the active map leaves the ship without one."""
    if cabin_map.status == MapStatus.ARCHIVED:
        raise CabinMapNotDraftError(detail=f'Map version {cabin_map.version} is already archived.')
    return update_instance(cabin_map, {'status': MapStatus.ARCHIVED})


# -- Zones

@transaction.atomic
def replace_zones(cabin_map: CabinMap, zones: list) -> list:
    """Replace all of a draft's zones. Each links a cabin of the ship, once, and lies within the plan."""
    _require_draft(cabin_map)
    _require_plan(cabin_map)
    usable = _usable_cabins(cabin_map)
    errors, seen = [], set()
    for index, zone in enumerate(zones):
        errors += _zone_errors(cabin_map, zone, usable, taken=seen, field=f'zones[{index}].')
        seen.add(zone['cabin_id'])
    _raise(errors)

    cabin_map.cabinmapzone_set.all().delete()
    return CabinMapZone.objects.bulk_create([CabinMapZone(map=cabin_map, **zone) for zone in zones])


@transaction.atomic
def update_zone(zone: CabinMapZone, changes: dict) -> CabinMapZone:
    """Change one zone of a draft: its shape, or the cabin it links to."""
    cabin_map = zone.map
    _require_draft(cabin_map)
    changed = {'cabin_id': zone.cabin_id, 'polygon': zone.polygon, **changes}
    others = set(cabin_map.cabinmapzone_set.exclude(id=zone.id).values_list('cabin_id', flat=True))
    _raise(_zone_errors(cabin_map, changed, _usable_cabins(cabin_map), taken=others, field=''))
    return update_instance(zone, changes)


# -- Rules

def _require_draft(cabin_map) -> None:
    if cabin_map.status != MapStatus.DRAFT:
        raise CabinMapNotDraftError(detail=f'Map version {cabin_map.version} is {cabin_map.status}.')


def _require_plan(cabin_map) -> None:
    if not (cabin_map.svg_url or cabin_map.raster_url):
        raise ValidationFailedError(errors=[{'field': 'file', 'message': 'Upload the deck plan first'}])


def _zone_errors(cabin_map, zone, usable, *, taken, field) -> list:
    """What's wrong with one zone: its cabin (usable, and not already on the map), and its points (within the plan)."""
    errors = []
    if zone['cabin_id'] not in usable:
        errors.append({'field': f'{field}cabin_id', 'message': 'No current cabin of the ship with this id'})
    elif zone['cabin_id'] in taken:
        errors.append({'field': f'{field}cabin_id', 'message': 'The cabin already has a zone on this map'})
    if any(not (0 <= x <= cabin_map.width and 0 <= y <= cabin_map.height) for x, y in zone['polygon']['points']):
        size = f'0 to {cabin_map.width:g} across and 0 to {cabin_map.height:g} down'
        errors.append({'field': f'{field}polygon', 'message': f'Every point must be within the plan, {size}'})
    return errors


def _usable_cabins(cabin_map) -> set:
    """The cabins a zone may link: the ship's current cabins, and any the map already has (archived since)."""
    linked = cabin_map.cabinmapzone_set.values_list('cabin_id', flat=True)
    return set(Cabin.objects.filter(Q(ship_id=cabin_map.ship_id, is_archived=False) | Q(id__in=linked))
               .values_list('id', flat=True))


def _raise(errors) -> None:
    if errors:
        raise ValidationFailedError(detail='Some zones can\'t be saved.', errors=errors)


# -- Helpers

def _lock(ship) -> Ship:
    return Ship.objects.select_for_update().get(pk=ship.pk)


def _next_version(ship) -> int:
    """One more than the ship's highest version, archived ones included: versions are never reused."""
    return (ship.cabinmap_set.aggregate(highest=Max('version'))['highest'] or 0) + 1


def _current_cabins(cabin_map):
    return Cabin.objects.filter(ship_id=cabin_map.ship_id, is_archived=False).order_by('number')


def _match(labels, cabins, *, taken):
    """The first label naming a cabin not suggested yet, with that cabin; otherwise the first label, and no cabin."""
    for label in labels:
        cabin = cabins.get(_cabin_key(label))
        if cabin and cabin.id not in taken:
            return label, cabin
    return (labels[0] if labels else None), None


def _cabin_key(label) -> str:
    """A label as a cabin number to match: "cabin-402", "Cabin 402" and "402" all match cabin 402."""
    return re.sub(r'^cabin[-_\s]*', '', label.strip(), flags=re.IGNORECASE).lower()


def _forget_file(url) -> None:
    """Once the change commits, delete a plan no map uses any more (a copied map shares its original's)."""
    def delete_if_unused():
        if not CabinMap.objects.filter(Q(svg_url=url) | Q(raster_url=url)).exists():
            delete_file(url)
    if url:
        transaction.on_commit(delete_if_unused, robust=True)
