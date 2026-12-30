from django.contrib.postgres.functions import RandomUUID
from django.db import models
from django.db.models import Q
from django.db.models.functions import Coalesce
from django.utils import timezone

from common.enums import DiscountKind, DiscountStatus, DiscountTargetKind, SalesChannel
from common.fields import PostgresEnumField
from common.functions import TxNow

# The statuses the time window decides between; ended and cancelled discounts stay as they are.
OPEN = [DiscountStatus.SCHEDULED, DiscountStatus.ACTIVE]


def status_is(status, now) -> Q:
    """A filter for the discounts whose current_status is `status` at `now`."""
    is_open = Q(status__in=OPEN)
    return {
        DiscountStatus.SCHEDULED: is_open & Q(starts_at__gt=now),
        DiscountStatus.ACTIVE: is_open & Q(starts_at__lte=now, ends_at__gt=now),
        DiscountStatus.ENDED: Q(status=DiscountStatus.ENDED) | (is_open & Q(ends_at__lte=now)),
        DiscountStatus.CANCELLED: Q(status=DiscountStatus.CANCELLED),
    }[status]


class Discount(models.Model):
    """
    A percentage or amount off the rack price of the cabins in a scope (spec J), for a channel, during a window. The
    window decides: the discount applies from `starts_at` until `ends_at`, even before the minute-by-minute sweep
    records its status.
    """
    id = models.UUIDField(primary_key=True, db_default=RandomUUID())
    name = models.TextField(null=False)
    kind = PostgresEnumField('discount_kind', choices=DiscountKind.choices, null=False)
    value = models.DecimalField(max_digits=10, decimal_places=4, null=False)
    # Not in db.html: the currency of a fixed discount's amount. It applies only to prices in that currency.
    currency = models.CharField(max_length=3, null=True)
    channel = PostgresEnumField('sales_channel', db_default=SalesChannel.BOTH, choices=SalesChannel.choices, null=False)
    starts_at = models.DateTimeField(null=False)
    ends_at = models.DateTimeField(null=False)
    min_margin_b2b = models.DecimalField(max_digits=6, decimal_places=4, db_default=0.05, null=False)
    min_margin_b2c = models.DecimalField(max_digits=6, decimal_places=4, db_default=0.10, null=False)
    status = PostgresEnumField('discount_status', db_default=DiscountStatus.SCHEDULED, choices=DiscountStatus.choices,
                               null=False)
    created_at = models.DateTimeField(db_default=TxNow(), null=False)

    created_by = models.ForeignKey('myauth.User', on_delete=models.RESTRICT, null=True,
                                   db_index=False, db_column='created_by')

    class Meta:
        db_table = 'discounts'
        constraints = [
            models.CheckConstraint(condition=Q(currency__regex=r'^[A-Z]{3}$'), name='discounts_currency_check'),
            # A fixed amount is in a currency; a percentage is not.
            models.CheckConstraint(
                condition=Q(kind=DiscountKind.FIXED, currency__isnull=False) |
                          Q(kind=DiscountKind.PERCENT, currency__isnull=True),
                name='ck_discount_currency',
            ),
        ]
        indexes = [
            # The minute-by-minute sweep looks for open discounts whose window has started or ended.
            models.Index(fields=['starts_at', 'ends_at'], condition=Q(status__in=OPEN), name='idx_discounts_open'),
        ]

    @property
    def current_status(self) -> str:
        """The status the window gives, before the sweep records it: scheduled, active, then ended."""
        if self.status not in OPEN:
            return self.status
        now = timezone.now()
        if now < self.starts_at:
            return DiscountStatus.SCHEDULED
        if now < self.ends_at:
            return DiscountStatus.ACTIVE
        return DiscountStatus.ENDED

    @property
    def scope(self) -> dict:
        """The sailings, cabin categories and cabins the discount covers, as the API takes and returns them."""
        targets = self.discounttarget_set.all()
        return {f'{kind}_ids': sorted((getattr(target, f'{kind}_id') for target in targets
                                       if target.target_kind == kind), key=str)
                for kind in DiscountTargetKind}

class DiscountTarget(models.Model):
    # Since composite primary keys don't support generated columns, add a surrogate primary key with a unique
    # constraint for now.
    id = models.UUIDField(primary_key=True, db_default=RandomUUID())

    target_kind = models.TextField(choices=DiscountTargetKind.choices, null=False)

    discount = models.ForeignKey(Discount, on_delete=models.CASCADE, null=False, db_index=False)
    sailing = models.ForeignKey('seasons_sailings.Sailing', on_delete=models.CASCADE, null=True, db_index=False)
    category = models.ForeignKey('catalogs.CabinCategory', on_delete=models.CASCADE, null=True, db_index=False)
    cabin = models.ForeignKey('ships_cabins.Cabin', on_delete=models.CASCADE, null=True, db_index=False)

    # Whichever of cabin, category or sailing is set (ck_target_exactly_one makes it exactly one), so it is never null.
    # db.html makes (discount_id, target_kind, target_id) the primary key; Django can't put a generated column in a
    # composite primary key, so the table has a surrogate id and that triple is a unique constraint instead.
    target_id = models.GeneratedField(
        expression=Coalesce(models.F('cabin_id'), models.F('category_id'), models.F('sailing_id')),
        output_field=models.UUIDField(),
        db_persist=True,
        null=False,
    )

    class Meta:
        db_table = 'discount_targets'
        constraints = [
            models.CheckConstraint(
                condition=models.Q(target_kind__in=DiscountTargetKind.values),
                name='discount_targets_target_kind_check',
            ),
            models.CheckConstraint(
                condition=(
                    (models.Q(target_kind=DiscountTargetKind.SAILING) &
                     models.Q(sailing__isnull=False, category__isnull=True, cabin__isnull=True)) |
                    (models.Q(target_kind=DiscountTargetKind.CATEGORY) &
                     models.Q(sailing__isnull=True, category__isnull=False, cabin__isnull=True)) |
                    (models.Q(target_kind=DiscountTargetKind.CABIN) &
                     models.Q(sailing__isnull=True, category__isnull=True, cabin__isnull=False))
                ),
                name='ck_target_exactly_one',
            ),
            models.UniqueConstraint(
                fields=['discount', 'target_kind', 'target_id'],
                name='discount_targets_discount_id_target_kind_target_id_key',
            ),
        ]
        # db.html section 15: lookup indexes on the discount_targets foreign keys. The unique constraint above
        # already covers lookups by discount.
        indexes = [
            models.Index(fields=['sailing'], name='idx_discount_targets_sailing'),
            models.Index(fields=['category'], name='idx_discount_targets_category'),
            models.Index(fields=['cabin'], name='idx_discount_targets_cabin'),
        ]

