import uuid
from datetime import datetime
from typing import Optional

from ninja import Schema
from pydantic import Field

from common.realtime import EVENT_ID


# -- Requests
class EventsQuery(Schema):
    room: str = Field(description='e.g. `sailing:{sailing_id}`, `ship:{ship_id}`, `company` or `user:{your id}`')
    after: Optional[str] = Field(default=None, pattern=EVENT_ID, description=(
        'The id of the last event you have. Without it, every event still kept'))


# -- Responses
class EventUserOut(Schema):
    id: uuid.UUID
    name: Optional[str] = Field(description='Only with `lock.view_names`')


class EventOut(Schema):
    type: str = Field(description='e.g. `hold.created`, `pricing.updated`')
    room: str
    id: str = Field(description='Later events have greater ids')
    ts: datetime
    by_user: Optional[EventUserOut] = Field(description='Who made the change. None for the background sweeps')
    data: dict
