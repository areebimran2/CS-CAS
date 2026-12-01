from typing import List, Optional

from ninja import Schema
from pydantic_extra_types.coordinate import Latitude, Longitude


class PlacePredictionOut(Schema):
    place_id: str
    description: str

class PlacesPredictionsOut(Schema):
    predictions: List[PlacePredictionOut]

class PlaceDetailsOut(Schema):
    place_id: str
    name: str
    lat: Latitude
    lng: Longitude
    tz: Optional[str] = None
