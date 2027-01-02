"""
The ASGI application: HTTP requests go to Django, and WebSockets (/ws) to realtime/routing.py. Daphne serves it,
and `manage.py runserver` uses Daphne too.

WebSockets are open to any origin, as the API is: a socket signs in by sending an access token, not with cookies, so
another site's page can't use the browser's sign-in.
"""
import os

from django.core.asgi import get_asgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'cs_cas.settings')
http_application = get_asgi_application()  # sets Django up, so it comes before importing the consumers

from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402

from realtime.routing import websocket_urlpatterns  # noqa: E402

application = ProtocolTypeRouter({
    'http': http_application,
    'websocket': URLRouter(websocket_urlpatterns),
})
