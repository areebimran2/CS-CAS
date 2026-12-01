import uuid
from typing import List, Optional

from ninja import FilterSchema, ModelSchema, Schema

from common.enums import MapStatus
from common.schemas import OptionalStr
from ships_cabins.models import CabinMap, CabinMapZone

# -- Requests


class CabinMapIn(Schema):
    notes: OptionalStr = None


class CabinMapFilter(FilterSchema):
    status: Optional[MapStatus] = None


class CabinZoneIn(Schema):
    cabin_id: uuid.UUID
    polygon: dict


class CabinZonesIn(Schema):
    zones: List[CabinZoneIn]


# -- Responses

class CabinZoneOut(ModelSchema):
    cabin_id: uuid.UUID

    class Meta:
        model = CabinMapZone
        fields = ['id', 'polygon']


class CabinMapOut(ModelSchema):
    status: MapStatus
    zones: List[CabinZoneOut]

    class Meta:
        model = CabinMap
        fields = ['id', 'version', 'svg_url', 'raster_url', 'notes']


class DetectedZoneOut(Schema):
    """A region found in the SVG, with the cabin whose number matches its label, if any."""
    label: Optional[str]
    polygon: dict
    suggested_cabin_id: Optional[uuid.UUID] = None
