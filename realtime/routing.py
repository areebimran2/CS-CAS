"""The WebSocket routes, served by cs_cas/asgi.py."""
from django.urls import path

from realtime.consumers import EventsConsumer

websocket_urlpatterns = [
    path('ws', EventsConsumer.as_asgi()),
]
