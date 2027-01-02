"""
Helpers for tests. The matching pytest fixtures (make_user, superuser, superuser_client) are in conftest.py.
"""
from django.test import Client
from ninja_jwt.tokens import AccessToken

from common import realtime

PASSWORD = 'correct-horse-battery-staple'  # the password of every user made by the make_user fixture


class ApiClient(Client):
    """
    Django's test client, signed in as `user` when one is given, and sending JSON bodies by default:

        ApiClient(user).post('/api/routes', {'name': 'Adriatic', 'legs': [...]})
    """

    def __init__(self, user=None, **kwargs):
        headers = kwargs.pop('headers', {})
        if user is not None:
            headers['Authorization'] = f'Bearer {AccessToken.for_user(user)}'
        super().__init__(headers=headers, **kwargs)

    def post(self, path, data=None, content_type='application/json', **extra):
        return super().post(path, data, content_type=content_type, **extra)

    def put(self, path, data=None, content_type='application/json', **extra):
        return super().put(path, data, content_type=content_type, **extra)

    def patch(self, path, data=None, content_type='application/json', **extra):
        return super().patch(path, data, content_type=content_type, **extra)


def published(room) -> list:
    """
    The types and data of the real-time events sent to `room` during the test, oldest first. Events are sent when the
    change commits, so the test makes it inside django_capture_on_commit_callbacks(execute=True).
    """
    return [(event['type'], event['data']) for event in realtime.events_after(room)]
