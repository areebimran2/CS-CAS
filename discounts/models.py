from django.contrib.postgres.functions import RandomUUID
from django.db import models
from django.db.models.functions import Coalesce

from common.enums import DiscountKind, DiscountStatus, DiscountTargetKind, SalesChannel
from common.fields import PostgresEnumField
from common.functions import TxNow


class Discount(models.Model):
    id = models.UUIDField(primary_key=True, db_default=RandomUUID())
    name = models.TextField(null=False)
    kind = PostgresEnumField('discount_kind', choices=DiscountKind.choices, null=False)
    value = models.DecimalField(max_digits=10, decimal_places=4, null=False)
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

