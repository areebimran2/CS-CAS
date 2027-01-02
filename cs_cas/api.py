"""
Mounts every resource router under /api, each once and with its full prefix, so every endpoint has exactly one docs
tag and the path rules hold (no trailing slash: /api/ships, /api/ships/{ship_id}). Sections follow the spec's
modules; common/tests/test_api_structure.py checks the conventions.
"""
from ninja import NinjaAPI, Redoc

from catalogs.api import (
    amenities_router,
    cabin_categories_router,
    cancellation_policies_router,
    custom_costs_router,
    fx_router,
    reserve_settings_router,
)
from common.access import DenyUndeclared
from common.exceptions import APIErrorManager
from cs_cas.docs import TAG_GROUPS, TAGS
from discounts.api import discounts_router
from import_export.api import exports_router, import_template_router, imports_router
from myadmin.api import permissions_router, roles_router, users_router
from myauth.api import auth_router, dashboard_router, me_router, push_subscriptions_router, tfa_router
from pricing.api import (
    bulk_pricing_router,
    cabin_overrides_router,
    list_pricing_router,
    pricing_router,
    sailing_margins_router,
    ship_custom_costs_router,
)
from realtime.api import events_router, locks_router
from reports.api import audit_router, report_schedules_router, reports_router
from routes.api import places_router, routes_router
from seasons_sailings.api import sailings_router, seasons_router
from selling.api import availability_router, bookings_router, holds_router, release_requests_router, zoho_router
from ships_cabins.api import cabin_maps_router, cabins_router, ships_router

api = NinjaAPI(docs=Redoc(),
               openapi_extra={"tags": TAGS, "x-tagGroups": TAG_GROUPS},
               # Endpoints must declare who may use them (see common/access.py); undeclared ones refuse everyone.
               auth=DenyUndeclared(),
               )

APIErrorManager(api)

ROUTERS = [
    # A. Sign-in, two-factor and my profile
    ('auth', auth_router),
    ('auth/2fa', tfa_router),
    ('me', me_router),

    # B. Admin: users, roles and permissions
    ('admin/users', users_router),
    ('admin/roles', roles_router),
    ('admin/permissions', permissions_router),

    # C. Catalogues: amenities, cabin categories, custom costs, FX, reserve and cancellation policies
    ('catalog/amenities', amenities_router),
    ('catalog/cabin-categories', cabin_categories_router),
    ('catalog/custom-costs', custom_costs_router),
    ('fx', fx_router),
    ('policies/reserve-settings', reserve_settings_router),
    ('policies/cancellation-policies', cancellation_policies_router),

    # D. Ships, cabin maps and cabins
    ('ships', ships_router),
    ('ships/{ship_id}/cabin-maps', cabin_maps_router),
    ('ships/{ship_id}/cabins', cabins_router),

    # E. Routes (Google Places)
    ('routes', routes_router),
    ('places', places_router),

    # F. Seasons and sailings
    ('seasons', seasons_router),
    ('sailings', sailings_router),

    # G, H. Pricing (sections G1-G4 of fields.html) and list pricing
    ('pricing', pricing_router),
    ('pricing/bulk', bulk_pricing_router),
    ('pricing/ships/{ship_id}/custom-costs', ship_custom_costs_router),
    ('pricing/sailings/{sailing_id}/cabins', cabin_overrides_router),
    ('pricing/sailings/{sailing_id}/margins', sailing_margins_router),
    ('pricing/list', list_pricing_router),

    # I. Sell, reserve and book (Zoho UC Ref)
    ('zoho', zoho_router),
    ('sailings/{sailing_id}/availability', availability_router),
    ('holds', holds_router),
    ('bookings', bookings_router),
    ('release-requests', release_requests_router),

    # J. Discounts and flash sales
    ('discounts', discounts_router),

    # K. Import and export (paths from spec section 12)
    ('import-template', import_template_router),
    ('imports', imports_router),
    ('exports', exports_router),

    # L. Reports and report schedules
    ('reports', reports_router),
    ('report-schedules', report_schedules_router),

    # M, N. The dashboard layout and browser push belong to the signed-in user
    ('me/dashboard', dashboard_router),
    ('me/push-subscriptions', push_subscriptions_router),
    # O. Real-time updates and collaborative locks (the WebSocket at /ws is described in docs/realtime.md)
    ('locks', locks_router),
    ('realtime/events', events_router),

    # Audit history (Plain_Spec section Q)
    ('audit-log', audit_router),
]

for prefix, router in ROUTERS:
    api.add_router(prefix, router)
