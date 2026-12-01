import httpx
from django.conf import settings

from common.exceptions import NotFoundError, UpstreamError

PLACES_BASE = 'https://places.googleapis.com/v1/places'


def _check(response: httpx.Response) -> dict:
    """The response's JSON, or the API error for a failed Google call (404 for an unknown place, otherwise 502)."""
    if response.status_code == 404:
        raise NotFoundError(detail='Google Places has no place with this id.')
    if response.is_error:
        raise UpstreamError(detail=f'Google Places responded {response.status_code}.')
    return response.json()


async def autocomplete(query: str) -> dict:
    """
    Suggests ports matching `query` (fields.html E1 "Port (Place Search)"), using Google Places autocomplete.
    """
    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(f'{PLACES_BASE}:autocomplete', json={'input': query}, headers={
                'Content-Type': 'application/json',
                'X-Goog-Api-Key': settings.GOOGLE_PLACES_API_KEY,
            })
    except httpx.HTTPError as exc:
        raise UpstreamError(detail=f'Google Places is unreachable: {exc}')
    data = _check(response)

    return {
        'predictions': [
            {'place_id': suggestion['placePrediction']['placeId'],
             'description': suggestion['placePrediction']['text']['text']}
            for suggestion in data.get('suggestions', []) if 'placePrediction' in suggestion
        ],
    }


async def get_place_details(place_id: str) -> dict:
    """
    Returns what a route leg stores for a place chosen from the suggestions: Place ID, name, lat, lng, time zone.
    """
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(f'{PLACES_BASE}/{place_id}', headers={
                'Content-Type': 'application/json',
                'X-Goog-Api-Key': settings.GOOGLE_PLACES_API_KEY,
                'X-Goog-FieldMask': 'id,displayName,location,timeZone',
            })
    except httpx.HTTPError as exc:
        raise UpstreamError(detail=f'Google Places is unreachable: {exc}')
    data = _check(response)

    return {
        'place_id': data['id'],
        'name': data['displayName']['text'],
        'lat': data['location']['latitude'],
        'lng': data['location']['longitude'],
        'tz': (data.get('timeZone') or {}).get('id'),
    }
