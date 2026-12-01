"""
The refresh-token cookie. Setting it is HTTP work, so it happens here in the API layer; the services return the token
and whether the session is remembered.
"""
from django.conf import settings
from ninja.responses import Response


def response_with_session(session: dict) -> Response:
    """
    The access token response for a new or refreshed session (`access`, `refresh` and `cookie_max_age` from the
    service), with the refresh token set as an HTTP-only cookie.
    """
    response = Response({'access': session['access']})
    response.set_cookie(
        key=settings.REFRESH_COOKIE_KEY,
        value=str(session['refresh']),
        max_age=session['cookie_max_age'],
        httponly=True,
        secure=not settings.DEBUG,
        samesite='Strict',  # 'None' if the frontend is served from another site
    )
    return response


def response_without_session(body: dict) -> Response:
    """`body`, with the refresh cookie deleted."""
    response = Response(body)
    response.delete_cookie(settings.REFRESH_COOKIE_KEY)
    return response
