import uuid
from datetime import datetime, time
from typing import List, Optional

from ninja import FilterSchema, Schema
from pydantic import EmailStr, Field, model_validator

from common.enums import FileFormat, Report, ReportFrequency
from common.exceptions import ValidationFailedError
from common.schemas import NonEmptyStr, OptionalStr
from reports.schemas.reports import ReportFilter

# -- Requests


class ReportScheduleIn(Schema):
    """A report emailed to recipients on a schedule (fields.html L2)."""
    name: NonEmptyStr
    report: Report
    filters: ReportFilter = ReportFilter()
    format: FileFormat = FileFormat.PDF
    frequency: ReportFrequency
    cron: OptionalStr = Field(default=None, description='Only for `frequency=cron`, e.g. "0 7 * * 1-5"')
    weekday: Optional[int] = Field(default=None, ge=1, le=7, description='1 is Monday. Weekly schedules only')
    day_of_month: Optional[int] = Field(default=None, ge=1, le=28, description='Monthly schedules only')
    send_at: time
    timezone: NonEmptyStr = Field(default='UTC', description='IANA name, e.g. Europe/Malta')
    recipients: List[EmailStr] = Field(min_length=1)
    is_active: bool = True

    @model_validator(mode='after')
    def fields_match_frequency(self):
        errors = []
        if (self.frequency == ReportFrequency.CRON) != (self.cron is not None):
            errors.append({'field': 'cron', 'message': 'Give a cron expression exactly when the frequency is cron'})
        if self.frequency == ReportFrequency.WEEKLY and self.weekday is None:
            errors.append({'field': 'weekday', 'message': 'Weekly schedules need a weekday'})
        if self.frequency == ReportFrequency.MONTHLY and self.day_of_month is None:
            errors.append({'field': 'day_of_month', 'message': 'Monthly schedules need a day of the month'})
        if errors:
            raise ValidationFailedError(errors=errors)
        return self


class ReportScheduleFilter(FilterSchema):
    report: Optional[Report] = None
    is_active: Optional[bool] = None


# -- Responses

class ReportScheduleOut(ReportScheduleIn):
    id: uuid.UUID
    next_run_at: Optional[datetime] = Field(description='None when the schedule is paused')
