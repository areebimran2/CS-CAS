from __future__ import annotations

from datetime import date, timedelta

from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import DateRangeField, RangeOperators
from django.contrib.postgres.functions import RandomUUID
from django.db import models

from common.functions import TxNow
from common.triggers import set_updated_at_trg


def season_period():
    """A season's days as a range: [start, end + 1), since the end date is inclusive."""
    return models.Func(models.F('start_date'), models.F('end_date') + 1, models.Value('[)'),
                       function='daterange', output_field=DateRangeField())


def sailing_period():
    """A sailing's nights as a range: [departure, departure + nights), so a ship can depart on the day it returns."""
    return models.Func(models.F('departure_date'), models.F('departure_date') + models.F('nights'),
                       models.Value('[)'), function='daterange', output_field=DateRangeField())


class Season(models.Model):
    id = models.UUIDField(primary_key=True, db_default=RandomUUID())
    name = models.TextField(null=False)
    start_date = models.DateField(null=False)
    end_date = models.DateField(null=False)
    default_margin_b2b = models.DecimalField(max_digits=6, decimal_places=4, null=False)
    default_margin_b2c = models.DecimalField(max_digits=6, decimal_places=4, null=False)
    is_archived = models.BooleanField(db_default=False, null=False)
    created_at = models.DateTimeField(db_default=TxNow(), null=False)
    updated_at = models.DateTimeField(db_default=TxNow(), null=False)

    ships = models.ManyToManyField('ships_cabins.Ship', related_name='season_ships', through='SeasonShip')

    class Meta:
        db_table = 'seasons'
        constraints = [
            models.UniqueConstraint(
                fields=['name'],
                name='seasons_name_key'
            ),
            models.CheckConstraint(
                condition=models.Q(start_date__lte=models.F('end_date')),
                name='season_nonempty'
            ),
            ExclusionConstraint(
                index_type='GIST',
                expressions=[(season_period(), RangeOperators.OVERLAPS)],
                name='seasons_no_overlap'
            )
        ]
        triggers = [
            set_updated_at_trg('trg_seasons_updated'),
        ]

    def contains(self, day: date) -> bool:
        return self.start_date <= day <= self.end_date

    def shared_days(self, other: Season):
        """The first and last day this season shares with `other` [start, end), or None if they don't overlap."""
        start = max(self.start_date, other.start_date)
        end = min(self.end_date + timedelta(days=1), other.end_date + timedelta(days=1))
        return (start, end - timedelta(days=1)) if start < end else None


class SeasonShip(models.Model):
    season = models.ForeignKey(Season, on_delete=models.CASCADE, null=False, db_index=False)
    ship = models.ForeignKey('ships_cabins.Ship', on_delete=models.RESTRICT, null=False, db_index=False)
    pk = models.CompositePrimaryKey('season_id', 'ship_id')

    class Meta:
        db_table = 'season_ships'


class Sailing(models.Model):
    id = models.UUIDField(primary_key=True, db_default=RandomUUID())
    departure_date = models.DateField(null=False)
    nights = models.IntegerField(null=False)
    is_archived = models.BooleanField(db_default=False, null=False)
    created_at = models.DateTimeField(db_default=TxNow(), null=False)
    updated_at = models.DateTimeField(db_default=TxNow(), null=False)

    season = models.ForeignKey(Season, on_delete=models.RESTRICT, null=False, db_index=False)
    ship = models.ForeignKey('ships_cabins.Ship', on_delete=models.RESTRICT, null=False, db_index=False)
    route = models.ForeignKey('routes.Route', on_delete=models.SET_NULL, null=True, db_index=False)

    class Meta:
        db_table = 'sailings'
        constraints = [
            models.CheckConstraint(
                condition=models.Q(nights__gt=0),
                name='sailings_nights_check'
            ),
            ExclusionConstraint(
                index_type='GIST',
                expressions=[
                    (models.F('ship'), RangeOperators.EQUAL),
                    (sailing_period(), RangeOperators.OVERLAPS),
                ],
                name='sailings_no_overlap_per_ship'
            )
        ]
        indexes = [
            models.Index(fields=['ship'], name='idx_sailings_ship'),
            models.Index(fields=['season'], name='idx_sailings_season'),
        ]
        triggers = [
            set_updated_at_trg('trg_sailings_updated'),
        ]

    @property
    def end_date(self) -> date:
        """The day the ship returns: the departure date plus the nights."""
        return self.departure_date + timedelta(days=self.nights)

    @property
    def ends_after_season(self) -> bool:
        """A warning only (spec F2): the ship returns after its season's end date."""
        return self.end_date > self.season.end_date

    def shared_nights(self, other: Sailing):
        """The first and last night this sailing shares with `other` [start, end), or None if they don't overlap."""
        start = max(self.departure_date, other.departure_date)
        end = min(self.end_date, other.end_date)
        return (start, end - timedelta(days=1)) if start < end else None

    def overlaps(self, other: Sailing) -> bool:
        """Whether both sailings are of the same ship and share a night, which sailings_no_overlap_per_ship forbids."""
        return self.ship_id == other.ship_id and self.shared_nights(other) is not None
