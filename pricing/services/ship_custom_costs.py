"""The custom costs offered for each ship's cabins (db.html: "Link cost applicability to ship")."""
from django.db import transaction

from catalogs.models import CustomCost
from common.exceptions import InUseError, ValidationFailedError
from pricing.models import ShipCustomCost


def custom_costs_of(ship) -> dict:
    """The custom costs offered for the ship, by label."""
    custom_costs = CustomCost.objects.filter(shipcustomcost__ship=ship).order_by('label')
    return {'ship_id': ship.id, 'custom_costs': list(custom_costs)}


def link_custom_costs(ship, custom_cost_ids) -> None:
    """Offer these custom costs for the ship. Ones it already offers are left as they are."""
    ShipCustomCost.objects.bulk_create([ShipCustomCost(ship=ship, custom_cost_id=custom_cost_id)
                                        for custom_cost_id in custom_cost_ids], ignore_conflicts=True)


@transaction.atomic
def replace_ship_custom_costs(ship, custom_cost_ids) -> dict:
    """
    Replace the custom costs offered for the ship. New ones must be active, and ones its pricing uses can't be removed.
    """
    offered = set(ShipCustomCost.objects.filter(ship=ship).values_list('custom_cost_id', flat=True))
    added, removed = set(custom_cost_ids) - offered, offered - set(custom_cost_ids)
    _require_active(added)
    _require_unused(ship, removed)

    ShipCustomCost.objects.filter(ship=ship, custom_cost_id__in=removed).delete()
    link_custom_costs(ship, added)
    return custom_costs_of(ship)


# -- Rules

def _require_active(custom_cost_ids):
    """Ensure only active custom costs are newly offered."""
    active = set(CustomCost.objects.filter(id__in=custom_cost_ids, is_active=True).values_list('id', flat=True))
    errors = [{'field': 'custom_cost_ids', 'message': f'No active custom cost with id {custom_cost_id}'}
              for custom_cost_id in custom_cost_ids - active]
    if errors:
        raise ValidationFailedError(detail='Some custom costs can\'t be offered for the ship.', errors=errors)


def _require_unused(ship, custom_cost_ids):
    """Ensure no custom cost the ship's pricing uses stops being offered."""
    labels = list(CustomCost.objects.filter(id__in=custom_cost_ids, cabincostcustom__cabin__ship=ship)
                  .distinct().order_by('label').values_list('label', flat=True))
    if labels:
        raise InUseError(detail=f'The ship\'s pricing uses these custom costs, so they can\'t be removed: '
                                f'{", ".join(labels)}.')
