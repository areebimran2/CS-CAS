import uuid
from typing import List, Literal, Optional, Tuple

from ninja import FilterSchema, ModelSchema, Schema
from pydantic import Field

from common.enums import MapStatus
from common.schemas import OptionalStr
from ships_cabins.models import CabinMap

# -- Requests


class CabinMapIn(Schema):
    notes: OptionalStr = None


class CabinMapFilter(FilterSchema):
    status: Optional[MapStatus] = None


class ZonePolygon(Schema):
    """A zone's outline: its corners in the plan's own coordinates (the SVG's viewBox, or the image's pixels)."""
    points: List[Tuple[float, float]] = Field(min_length=3, max_length=500, description=(
        '[[x, y], ...], within the map\'s width and height. A drawn box is its 4 corners'))


class CabinZoneIn(Schema):
    cabin_id: uuid.UUID = Field(description='A current cabin of the ship, once per map')
    polygon: ZonePolygon


class CabinZonesIn(Schema):
    zones: List[CabinZoneIn]


# -- Responses

class CabinRef(Schema):
    id: uuid.UUID
    number: str


class CabinZoneOut(Schema):
    id: uuid.UUID
    cabin_id: uuid.UUID
    cabin_number: str = Field(description='To label the zone on the plan')
    cabin_is_archived: bool = Field(description='A cabin archived since the map was drawn, shown greyed out')
    polygon: ZonePolygon

    @staticmethod
    def resolve_cabin_number(zone):
        return zone.cabin.number

    @staticmethod
    def resolve_cabin_is_archived(zone):
        return zone.cabin.is_archived


class CabinMapSummaryOut(ModelSchema):
    """A map version as the list shows it, without its zones."""
    status: MapStatus
    file_type: Optional[Literal['svg', 'raster']] = Field(description='The kind of plan uploaded, or None')

    class Meta:
        model = CabinMap
        fields = ['id', 'version', 'svg_url', 'raster_url', 'width', 'height', 'notes', 'created_at']


class CabinMapOut(CabinMapSummaryOut):
    """A map version with its zones: the deck plan staff click to select a cabin."""
    zones: List[CabinZoneOut]
    unmapped_cabins: List[CabinRef] = Field(description='The ship\'s current cabins with no zone on this map yet')

    @staticmethod
    def resolve_zones(cabin_map):
        return cabin_map.cabinmapzone_set.select_related('cabin').order_by('cabin__number')

    @staticmethod
    def resolve_unmapped_cabins(cabin_map):
        return cabin_map.unmapped_cabins()


class DetectedZoneOut(Schema):
    """A shape found in the SVG, with the cabin its label names, if any."""
    label: Optional[str] = Field(description='The name it was matched by, or else its first name')
    polygon: ZonePolygon
    suggested_cabin_id: Optional[uuid.UUID] = None


class DetectedZonesOut(Schema):
    zones: List[DetectedZoneOut]
    unmatched_cabins: List[CabinRef] = Field(description='The ship\'s current cabins no shape was matched to')
    skipped: int = Field(description='Shapes that couldn\'t be read: curved, rotated or skewed')
