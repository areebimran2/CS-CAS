"""
Per-cabin overrides (spec G3): a cabin's own base per passenger, currency and single multiplier on one sailing,
instead of its bulk set's. Its custom costs still come from bulk pricing.
"""
from django.db import transaction

from common.exceptions import NotFoundError, ValidationFailedError
from pricing.models import DEFAULT_SINGLE_MULTIPLIER, CabinCostOverride
from pricing.services import events
from pricing.services.costs import bulk_set_of, cabin_cost
from seasons_sailings.models import Sailing
from ships_cabins.services.ships import require_ship_currency


@transaction.atomic
def set_cabin_override(sailing, cabin, changes: dict, *, updated_by) -> dict:
    """
    Create or update the cabin's override on the sailing, changing only the fields in `changes`. A new override starts
    from the cabin's bulk price. Returns the cabin's cost.
    """
    # Locked so the sailing's season and ship can't change while it's priced (replace_sailing locks it too).
    Sailing.objects.select_for_update().get(pk=sailing.pk)
    _require_current(sailing, cabin)

    override = CabinCostOverride.objects.filter(sailing=sailing, cabin=cabin).first() or _new_override(sailing, cabin)
    for field, value in changes.items():
        setattr(override, field, value)
    _require_complete(override)
    require_ship_currency(sailing.ship, override.currency)

    override.updated_by = updated_by
    override.save()
    events.prices_changed(sailing, cabin_ids=[cabin.id], price=override, by=updated_by)
    return cabin_cost(sailing, cabin)


@transaction.atomic
def delete_cabin_override(sailing, cabin, *, user) -> None:
    """Remove the cabin's override on the sailing, so its bulk price applies again."""
    deleted, _ = CabinCostOverride.objects.filter(sailing=sailing, cabin=cabin).delete()
    if not deleted:
        raise NotFoundError(detail='The cabin has no override on this sailing.')
    events.prices_changed(sailing, cabin_ids=[cabin.id], by=user)


def _new_override(sailing, cabin):
    """A new override, starting from the cabin's bulk price. Without one, the base and currency must be given."""
    bulk_set = bulk_set_of(sailing, cabin)
    if bulk_set is None:
        return CabinCostOverride(sailing=sailing, cabin=cabin, base_per_pax=None, currency=None,
                                 single_multiplier=DEFAULT_SINGLE_MULTIPLIER)
    return CabinCostOverride(sailing=sailing, cabin=cabin, base_per_pax=bulk_set.base_per_pax,
                             currency=bulk_set.currency, single_multiplier=bulk_set.single_multiplier)


# -- Rules

def _require_current(sailing, cabin):
    """Ensure only current sailings and cabins are priced."""
    errors = [{'field': f'{name}_id', 'message': f'The {name} is archived'}
              for name, record in [('sailing', sailing), ('cabin', cabin)] if record.is_archived]
    if errors:
        raise ValidationFailedError(errors=errors)


def _require_complete(override):
    """Ensure the override has a whole price. A cabin without a bulk price to start from needs it all sent."""
    errors = [{'field': field, 'message': 'Required'}
              for field in ['base_per_pax', 'currency', 'single_multiplier'] if getattr(override, field) is None]
    if errors:
        raise ValidationFailedError(detail='An override needs a base per passenger, currency and single multiplier.',
                                    errors=errors)
