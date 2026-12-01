import uuid

from django.shortcuts import get_object_or_404
from ninja import PatchDict, Query, Router
from ninja_extra import paginate
from ninja_extra.schemas import NinjaPaginationResponseSchema

from common.access import requires
from routes.models import Route
from routes.schemas import RouteDetailOut, RouteFilter, RouteIn, RouteOut
from routes.services import routes as service

router = Router(tags=['E1. Routes'])


@router.get('', response=NinjaPaginationResponseSchema[RouteOut])
@requires('routes.view')
@paginate()
def list_routes(request, filters: Query[RouteFilter]):
    """
    Returns the routes (the ports a ship visits, in order) by name. By default only current routes;
    `?archived=true` lists archived ones and `?archived=all` both. `?search=` matches the name.
    """
    return filters.filter(service.routes_with_leg_count())


@router.post('', response=RouteDetailOut)
@requires('routes.create')
def create_route(request, payload: RouteIn):
    """
    Creates a route with its legs. The first leg is usually the departure port.
    """
    return service.create_route(**payload.dict())


@router.get('/{route_id}', response=RouteDetailOut)
@requires('routes.view')
def get_route(request, route_id: uuid.UUID):
    """
    Returns a route with its legs in order.
    """
    return get_object_or_404(Route, id=route_id)


@router.put('/{route_id}', response=RouteDetailOut)
@requires('routes.edit')
def update_route(request, payload: PatchDict[RouteIn], route_id: uuid.UUID):
    """
    Updates a route. Only the fields sent are changed; sending `legs` replaces all of the route's legs.
    """
    route = get_object_or_404(Route, id=route_id)
    return service.update_route(route, payload)


@router.post('/{route_id}/archive', response=RouteDetailOut)
@requires('routes.edit')
def archive_route(request, route_id: uuid.UUID):
    """
    Archives a route, which hides it from the default route list and from the choices for new sailings. Sailings
    that use it keep it.
    """


@router.post('/{route_id}/unarchive', response=RouteDetailOut)
@requires('routes.edit')
def unarchive_route(request, route_id: uuid.UUID):
    """
    Restores an archived route.
    """


@router.delete('/{route_id}', response={204: None})
@requires('routes.delete')
def delete_route(request, route_id: uuid.UUID):
    """
    Deletes a route that no sailing uses. Otherwise responds 409 `IN_USE`; archive it instead.
    """
