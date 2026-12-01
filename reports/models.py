from django.contrib.postgres.fields import ArrayField
from django.contrib.postgres.functions import RandomUUID
from django.db import models

from common.enums import FileFormat, Report, ReportFrequency
from common.functions import TxNow
from common.triggers import set_updated_at_trg

# db.html section 13 also sketches an optional fact table (fact_utilization) and materialized views for the reports.
# They will be added with the reports themselves.


class AuditLog(models.Model):
    id = models.UUIDField(primary_key=True, db_default=RandomUUID())
    entity = models.TextField(null=False)  # -- e.g., 'pricing', 'discount'
    entity_id = models.UUIDField(null=True)
    action = models.TextField(null=False)  # -- e.g., 'create','update','archive','override'
    before = models.JSONField(null=True)
    after = models.JSONField(null=True)
    ts = models.DateTimeField(db_default=TxNow(), null=False)

    actor = models.ForeignKey('myauth.User', on_delete=models.SET_NULL, null=True, db_index=False)

    class Meta:
        db_table = 'audit_log'
        indexes = [
            models.Index(fields=['entity', 'entity_id'], name='idx_audit_entity'),
        ]


class ReportSchedule(models.Model):
    """A report emailed to recipients on a schedule (fields.html L2). Not in db.html."""
    id = models.UUIDField(primary_key=True, db_default=RandomUUID())
    name = models.TextField(null=False)
    report = models.TextField(choices=Report.choices, null=False)
    filters = models.JSONField(null=False)  # see reports/schemas/reports.py ReportFilter
    format = models.TextField(choices=FileFormat.choices, null=False)
    frequency = models.TextField(choices=ReportFrequency.choices, null=False)
    cron = models.TextField(null=True)  # only for frequency = cron
    weekday = models.IntegerField(null=True)  # 1 = Monday; weekly schedules
    day_of_month = models.IntegerField(null=True)  # monthly schedules
    send_at = models.TimeField(null=False)
    timezone = models.TextField(db_default='UTC', null=False)  # IANA name
    recipients = ArrayField(base_field=models.TextField(), null=False)
    is_active = models.BooleanField(db_default=True, null=False)
    next_run_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(db_default=TxNow(), null=False)
    updated_at = models.DateTimeField(db_default=TxNow(), null=False)

    created_by = models.ForeignKey('myauth.User', on_delete=models.RESTRICT, null=True,
                                   db_index=False, db_column='created_by')

    class Meta:
        db_table = 'report_schedules'
        constraints = [
            models.CheckConstraint(condition=models.Q(report__in=Report.values),
                                   name='report_schedules_report_check'),
            models.CheckConstraint(condition=models.Q(format__in=FileFormat.values),
                                   name='report_schedules_format_check'),
            models.CheckConstraint(condition=models.Q(frequency__in=ReportFrequency.values),
                                   name='report_schedules_frequency_check'),
            models.CheckConstraint(condition=models.Q(weekday__gte=1, weekday__lte=7),
                                   name='report_schedules_weekday_check'),
            models.CheckConstraint(condition=models.Q(day_of_month__gte=1, day_of_month__lte=28),
                                   name='report_schedules_day_of_month_check'),
            # A cron expression is given exactly when the frequency is cron
            models.CheckConstraint(
                condition=models.Q(frequency=ReportFrequency.CRON, cron__isnull=False) |
                          (~models.Q(frequency=ReportFrequency.CRON) & models.Q(cron__isnull=True)),
                name='report_schedules_cron_check',
            ),
        ]
        triggers = [
            set_updated_at_trg('trg_report_schedules_updated'),
        ]
