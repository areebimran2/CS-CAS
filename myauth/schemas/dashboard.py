from typing import List, Optional

from ninja import Schema
from pydantic import Field

from common.enums import DashboardWidget


class WidgetPlacement(Schema):
    """Where one widget sits on the dashboard grid."""
    widget: DashboardWidget
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    width: int = Field(ge=1)
    height: int = Field(ge=1)


class DashboardLayout(Schema):
    """
    The signed-in user's dashboard (fields.html M2). The same shape is sent and returned. The FX mode preference is
    part of the profile's `preferences` (`PUT /api/me`).
    """
    widgets: List[WidgetPlacement]
    default_date_range_days: Optional[int] = Field(default=None, ge=1, description='How far ahead lists look')
