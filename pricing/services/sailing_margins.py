"""
The B2B and B2C margins in force on each sailing (spec G4): its own override if it has one, otherwise its season's
defaults, which then follow any change to the season.
"""
import uuid
from typing import Dict

from django.db import transaction

from common.exceptions import NotFoundError
from pricing.models import SailingMargin
from pricing.services import events
from seasons_sailings.models import Sailing


def margins_in_force(sailings) -> Dict[uuid.UUID, dict]:
    """Each sailing's margins by sailing id, read in one query."""
    rows = Sailing.objects.filter(id__in=[sailing.id for sailing in sailings]).select_related('season', 'sailingmargin')
    return {sailing.id: _margins(sailing) for sailing in rows}


def sailing_margins(sailing) -> dict:
    """The sailing's margins in force."""
    return margins_in_force([sailing])[sailing.id]


@transaction.atomic
def replace_sailing_margins(sailing, *, updated_by, **fields) -> dict:
    """Set the sailing's own B2B and B2C margins, replacing any earlier ones. Returns the margins in force."""
    # Locked so two users setting the sailing's margins at once are applied one after the other (as set_cabin_override).
    Sailing.objects.select_for_update().get(pk=sailing.pk)
    SailingMargin.objects.update_or_create(sailing=sailing, defaults={**fields, 'updated_by': updated_by})
    events.prices_changed(sailing, by=updated_by)
    return sailing_margins(sailing)


@transaction.atomic
def delete_sailing_margins(sailing, *, user) -> None:
    """Remove the sailing's own margins, so its season's defaults apply again."""
    deleted, _ = SailingMargin.objects.filter(sailing=sailing).delete()
    if not deleted:
        raise NotFoundError(detail='The sailing has no margin override.')
    events.prices_changed(sailing, by=user)


def _margins(sailing) -> dict:
    """The sailing's override if it has one, otherwise its season's defaults."""
    # A sailing without an override has no `sailingmargin`; getattr's default covers the missing reverse one-to-one.
    override = getattr(sailing, 'sailingmargin', None)
    if override:
        b2b, b2c = override.margin_b2b, override.margin_b2c
    else:
        b2b, b2c = sailing.season.default_margin_b2b, sailing.season.default_margin_b2c
    return {'sailing_id': sailing.id, 'margin_b2b': b2b, 'margin_b2c': b2c, 'overridden': override is not None}
