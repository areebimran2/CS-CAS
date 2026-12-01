from .amenities import router as amenities_router
from .cabin_categories import router as cabin_categories_router
from .cancellation_policies import router as cancellation_policies_router
from .custom_costs import router as custom_costs_router
from .fx import router as fx_router
from .reserve_settings import router as reserve_settings_router

__all__ = ['amenities_router', 'cabin_categories_router', 'cancellation_policies_router', 'custom_costs_router',
           'fx_router', 'reserve_settings_router']
