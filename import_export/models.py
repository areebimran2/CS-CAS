from django.contrib.postgres.functions import RandomUUID
from django.db import models

from common.enums import ImportErrorPolicy, ImportModule
from common.functions import TxNow


class ImportRun(models.Model):
    """
    A committed CSV import and its result, so a retry with the same Idempotency-Key returns the first result instead
    of importing twice (spec2: "idempotency keys for POST actions (reservations/bookings/imports)"). Not in db.html.
    """
    id = models.UUIDField(primary_key=True, db_default=RandomUUID())
    module = models.TextField(choices=ImportModule.choices, null=False)
    error_policy = models.TextField(choices=ImportErrorPolicy.choices, null=False)
    file_name = models.TextField(null=False)
    result = models.JSONField(null=False)  # import_export/schemas/imports.py ImportResultOut
    idempotency_key = models.TextField(null=True)
    created_at = models.DateTimeField(db_default=TxNow(), null=False)

    created_by = models.ForeignKey('myauth.User', on_delete=models.RESTRICT, null=True,
                                   db_index=False, db_column='created_by')

    class Meta:
        db_table = 'import_runs'
        constraints = [
            models.CheckConstraint(condition=models.Q(module__in=ImportModule.values),
                                   name='import_runs_module_check'),
            models.CheckConstraint(condition=models.Q(error_policy__in=ImportErrorPolicy.values),
                                   name='import_runs_error_policy_check'),
            models.UniqueConstraint(fields=['idempotency_key'], name='import_runs_idempotency_key_key'),
        ]
