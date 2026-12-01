import uuid
from datetime import datetime

from ninja import Schema
from pydantic import HttpUrl


class PushSubscriptionKeysIn(Schema):
    p256dh: str
    auth: str


class PushSubscriptionIn(Schema):
    """A browser's Web Push subscription, as returned by `PushManager.subscribe()` (spec2 section 9, VAPID)."""
    endpoint: HttpUrl
    keys: PushSubscriptionKeysIn


class PushSubscriptionOut(Schema):
    id: uuid.UUID
    endpoint: HttpUrl
    created_at: datetime


class VapidKeyOut(Schema):
    public_key: str
