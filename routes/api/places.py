from ninja import Router

from common.access import requires_any
from routes.schemas import PlaceDetailsOut, PlacesPredictionsOut
from routes.services import places as service

router = Router(tags=['E2. Places'])


@router.get('/autocomplete', response=PlacesPredictionsOut)
@requires_any('routes.create', 'routes.edit')
async def get_places_autocomplete(request, query: str):
    """
    Suggests ports matching `query`, using Google Places autocomplete.
    """
    return await service.autocomplete(query)


@router.get('/{place_id}', response=PlaceDetailsOut)
@requires_any('routes.create', 'routes.edit')
async def get_place_details(request, place_id: str):
    """
    Returns what a route leg needs for a place chosen from the suggestions: its Place ID, latitude, longitude and
    time zone.
    """
    return await service.get_place_details(place_id)
