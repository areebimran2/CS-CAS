from .auth import router as auth_router
from .dashboard import router as dashboard_router
from .me import router as me_router
from .push_subscriptions import router as push_subscriptions_router
from .tfa import router as tfa_router

__all__ = ['auth_router', 'dashboard_router', 'me_router', 'push_subscriptions_router', 'tfa_router']
