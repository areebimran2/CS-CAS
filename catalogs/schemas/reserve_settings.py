from typing import Annotated, List

from ninja import ModelSchema, Schema
from pydantic import Field

from catalogs.models import ReserveSetting


class ReserveSettingsIn(Schema):
    """The defaults are the database's."""
    max_hold_minutes: int = Field(default=2880, gt=0)
    reminder_schedule_minutes: List[Annotated[int, Field(gt=0)]] = Field(default=[2880, 1440],
                                                                         description='Minutes before expiry')
    allow_extensions: bool = True
    max_extensions: int = Field(default=1, ge=0)
    extension_minutes: int = Field(default=1440, gt=0)


class ReserveSettingsOut(ModelSchema):
    class Meta:
        model = ReserveSetting
        fields = ['id', 'max_hold_minutes', 'reminder_schedule_minutes', 'allow_extensions', 'max_extensions',
                  'extension_minutes']
