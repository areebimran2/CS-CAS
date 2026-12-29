from django.contrib.postgres.functions import RandomUUID
from django.db import models
from django.utils import timezone

from common.enums import BookingStatus, HoldStatus, Occupancy, ReleaseRequestStatus, SalesChannel
from common.fields import PostgresEnumField
from common.functions import TxNow
from common.triggers import set_updated_at_trg

# Reserve settings and cancellation policies are admin-managed policies and live in catalogs.models.
# Columns marked "not in db.html" store what the field inventory (fields.html I2–I5) asks for.


class HoldQuerySet(models.QuerySet):
    def live(self):
        """The holds that hold their cabin now: active, and not yet past their expiry."""
        return self.filter(status=HoldStatus.ACTIVE, expires_at__gt=timezone.now())


class Hold(models.Model):
    """
    A cabin reserved on a sailing (spec I2) until `expires_at`. The expiry decides: a hold past it no longer holds its
    cabin, even before the minute-by-minute sweep records its status as expired.
    """
    id = models.UUIDField(primary_key=True, db_default=RandomUUID())
    uc_ref = models.TextField(null=False)
    expires_at = models.DateTimeField(null=False)
    status = PostgresEnumField('hold_status', db_default=HoldStatus.ACTIVE, choices=HoldStatus.choices, null=False)
    notes = models.TextField(null=True)  # not in db.html
    extension_count = models.IntegerField(db_default=0, null=False)  # not in db.html; limited by reserve settings
    next_reminder_at = models.DateTimeField(null=True)  # not in db.html; when the holder is next emailed a reminder
    idempotency_key = models.TextField(null=True)
    created_at = models.DateTimeField(db_default=TxNow(), null=False)
    updated_at = models.DateTimeField(db_default=TxNow(), null=False)

    user = models.ForeignKey('myauth.User', on_delete=models.RESTRICT, null=False, db_index=False)
    sailing = models.ForeignKey('seasons_sailings.Sailing', on_delete=models.CASCADE, null=False, db_index=False)
    cabin = models.ForeignKey('ships_cabins.Cabin', on_delete=models.RESTRICT, null=False, db_index=False)

    objects = HoldQuerySet.as_manager()

    class Meta:
        db_table = 'holds'
        constraints = [
            models.UniqueConstraint(
                fields=['idempotency_key'],
                name='holds_idempotency_key_key',
            ),
            # -- Only one ACTIVE hold per (sailing,cabin)
            models.UniqueConstraint(
                fields=['sailing', 'cabin'],
                condition=models.Q(status=HoldStatus.ACTIVE),
                name='uidx_holds_active',
            ),
            models.CheckConstraint(
                condition=models.Q(extension_count__gte=0),
                name='holds_extension_count_check',
            ),
        ]
        indexes = [
            models.Index(fields=['uc_ref'], name='idx_holds_uc_ref'),  # spec2 section 18: "uc_ref indexes"
            # The minute-by-minute sweeps look for active holds that are past their expiry or due a reminder.
            models.Index(fields=['expires_at'], condition=models.Q(status=HoldStatus.ACTIVE),
                         name='idx_holds_active_expiry'),
            models.Index(fields=['next_reminder_at'], condition=models.Q(status=HoldStatus.ACTIVE),
                         name='idx_holds_next_reminder'),
        ]
        triggers = [
            set_updated_at_trg('trg_holds_updated'),
        ]

    @property
    def current_status(self) -> str:
        """The status, reporting an active hold past its expiry as expired before the sweep records it."""
        if self.status == HoldStatus.ACTIVE and self.expires_at <= timezone.now():
            return HoldStatus.EXPIRED
        return self.status


class ReleaseRequest(models.Model):
    id = models.UUIDField(primary_key=True, db_default=RandomUUID())
    reason = models.TextField(null=True)
    # The holder's decision (status, decided_at, decided_by); not in db.html
    status = models.TextField(db_default=ReleaseRequestStatus.PENDING, choices=ReleaseRequestStatus.choices,
                              null=False)
    decided_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(db_default=TxNow(), null=False)

    hold = models.ForeignKey(Hold, on_delete=models.CASCADE, null=False, db_index=False)
    requested_by = models.ForeignKey('myauth.User', on_delete=models.RESTRICT, null=False,
                                     db_index=False, db_column='requested_by')
    decided_by = models.ForeignKey('myauth.User', on_delete=models.RESTRICT, null=True, related_name='+',
                                   db_index=False, db_column='decided_by')

    class Meta:
        db_table = 'release_requests'
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=ReleaseRequestStatus.values),
                name='release_requests_status_check',
            ),
            # A decision is recorded with when it was made
            models.CheckConstraint(
                condition=models.Q(status=ReleaseRequestStatus.PENDING, decided_at__isnull=True) |
                          (~models.Q(status=ReleaseRequestStatus.PENDING) & models.Q(decided_at__isnull=False)),
                name='release_requests_decided_at_check',
            ),
            # -- One open request per requester and hold
            models.UniqueConstraint(
                fields=['hold', 'requested_by'],
                condition=models.Q(status=ReleaseRequestStatus.PENDING),
                name='uidx_release_requests_pending',
            ),
        ]


class Booking(models.Model):
    id = models.UUIDField(primary_key=True, db_default=RandomUUID())
    uc_ref = models.TextField(null=False)
    snapshot = models.JSONField(null=False)
    status = PostgresEnumField('booking_status', db_default=BookingStatus.ACTIVE, choices=BookingStatus.choices,
                               null=False)
    occupancy = models.TextField(choices=Occupancy.choices, null=False)  # not in db.html
    # Not in db.html: the UC Ref's channel from Zoho (B2B or B2C), which the bookings reports filter by
    channel = PostgresEnumField('sales_channel', choices=SalesChannel.choices, null=False)
    notes = models.TextField(null=True)  # not in db.html
    idempotency_key = models.TextField(null=True)
    created_at = models.DateTimeField(db_default=TxNow(), null=False)
    updated_at = models.DateTimeField(db_default=TxNow(), null=False)

    sailing = models.ForeignKey('seasons_sailings.Sailing', on_delete=models.CASCADE, null=False, db_index=False)
    cabin = models.ForeignKey('ships_cabins.Cabin', on_delete=models.RESTRICT, null=False, db_index=False)
    user = models.ForeignKey('myauth.User', on_delete=models.RESTRICT, null=False, db_index=False)
    # Not in db.html: the hold this booking converted (none when booked directly), and the cancellation policy the
    # seller acknowledged when booking, which later decides the cancellation charge.
    hold = models.ForeignKey(Hold, on_delete=models.SET_NULL, null=True, db_index=False)
    cancellation_policy = models.ForeignKey('catalogs.CancellationPolicy', on_delete=models.RESTRICT, null=False,
                                            db_index=False)

    # The cancellation, once cancelled; not in db.html
    cancelled_at = models.DateTimeField(null=True)
    cancellation_charge = models.DecimalField(max_digits=14, decimal_places=4, null=True)
    cancellation_currency = models.CharField(max_length=3, null=True)
    cancellation_reason = models.TextField(null=True)
    cancelled_by = models.ForeignKey('myauth.User', on_delete=models.RESTRICT, null=True, related_name='+',
                                     db_index=False, db_column='cancelled_by')

    class Meta:
        db_table = 'bookings'
        constraints = [
            models.UniqueConstraint(
                fields=['idempotency_key'],
                name='bookings_idempotency_key_key',
            ),
            # -- Only one ACTIVE booking per (sailing,cabin)
            models.UniqueConstraint(
                fields=['sailing', 'cabin'],
                condition=models.Q(status=BookingStatus.ACTIVE),
                name='uidx_bookings_active',
            ),
            models.CheckConstraint(
                condition=models.Q(occupancy__in=Occupancy.values),
                name='bookings_occupancy_check',
            ),
            models.CheckConstraint(
                condition=models.Q(channel__in=[SalesChannel.B2B, SalesChannel.B2C]),
                name='bookings_channel_check',
            ),
            models.CheckConstraint(
                condition=models.Q(cancellation_currency__regex=r'^[A-Z]{3}$'),
                name='bookings_cancellation_currency_check',
            ),
            # A cancelled booking records when it was cancelled and the charge
            models.CheckConstraint(
                condition=(models.Q(status=BookingStatus.CANCELLED, cancelled_at__isnull=False,
                                    cancellation_charge__isnull=False, cancellation_currency__isnull=False) |
                           (~models.Q(status=BookingStatus.CANCELLED) & models.Q(cancelled_at__isnull=True))),
                name='bookings_cancelled_at_check',
            ),
        ]
        indexes = [
            models.Index(fields=['uc_ref'], name='idx_bookings_uc_ref'),  # spec2 section 18: "uc_ref indexes"
        ]
        triggers = [
            set_updated_at_trg('trg_bookings_updated'),
        ]
