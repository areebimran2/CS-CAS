"""
Bulk pricing (spec G2): one price for a ship's cabins of a category and/or deck, on chosen sailings of a season.

A bulk set is saved as one season_ship_costs row. Each targeted cabin on each sailing is then linked to it (a
CabinCost row) and given the bulk set's custom costs. Per-cabin overrides are kept: they still decide their cabins'
base, currency and multiplier, and the bulk price applies again once they're removed.
"""
from django.db import transaction

from catalogs.models import CustomCost
from common.enums import CustomCostMode
from common.exceptions import ValidationFailedError
from pricing.models import CabinCost, CabinCostCustom, CabinCostOverride, SeasonShipCost
from pricing.services import events
from pricing.services.ship_custom_costs import link_custom_costs
from seasons_sailings.models import Sailing, Season
from ships_cabins.models import Ship
from ships_cabins.services.cabins import cabins_matching
from ships_cabins.services.ships import require_ship_currency


@transaction.atomic
def set_bulk_pricing(*, season_id, ship_id, sailing_ids, target, base_per_pax, currency, single_multiplier,
                     custom_costs, created_by) -> dict:
    """
    Price the targeted cabins on each sailing, replacing their earlier bulk price and custom costs. Custom costs the
    ship doesn't offer yet are offered from now on ("auto-links to ship").
    """
    season = _require_current(Season, 'season_id', season_id)
    ship = _require_current(Ship, 'ship_id', ship_id)
    require_ship_currency(ship, currency)
    sailings = _lock_sailings(season, ship, sailing_ids)
    cabins = _target_cabins(ship, **target)
    custom_costs = _custom_costs(custom_costs)

    bulk_set = SeasonShipCost.objects.create(
        season=season, ship=ship, category_id=target['category_id'], deck=target['deck'],
        base_per_pax=base_per_pax, currency=currency, single_multiplier=single_multiplier, created_by=created_by)
    _price_cabins(bulk_set, sailings, cabins, custom_costs)
    link_custom_costs(ship, [custom_cost.id for custom_cost, _ in custom_costs])
    # Bulk sets that no longer price any cabin are no longer in force. The audit log keeps the history.
    SeasonShipCost.objects.filter(season=season, ship=ship, cabincost=None).delete()
    for sailing in sailings:
        events.prices_changed(sailing, cabin_ids=[cabin.id for cabin in cabins], price=bulk_set, by=created_by)

    return {
        'bulk_set': bulk_set,
        'sailings': len(sailings),
        'cabins_priced': len(cabins),
        'overrides_kept': CabinCostOverride.objects.filter(sailing__in=sailings, cabin__in=cabins).count(),
    }


def _price_cabins(bulk_set, sailings, cabins, custom_costs):
    """Link each cabin on each sailing to the bulk set, and give it exactly these custom costs."""
    on_these_cabins = {'sailing__in': sailings, 'cabin__in': cabins}
    CabinCost.objects.filter(**on_these_cabins).delete()
    CabinCostCustom.objects.filter(**on_these_cabins).delete()

    CabinCost.objects.bulk_create([CabinCost(sailing=sailing, cabin=cabin, season_ship_cost=bulk_set)
                                   for sailing in sailings for cabin in cabins])
    CabinCostCustom.objects.bulk_create([
        CabinCostCustom(sailing=sailing, cabin=cabin, custom_cost=custom_cost,
                        **_stored_value(custom_cost, value, bulk_set.currency))
        for sailing in sailings for cabin in cabins for custom_cost, value in custom_costs])


def _stored_value(custom_cost, value, currency) -> dict:
    """db.html keeps a fixed cost's amount in `value`, with its currency, and a percent cost's fraction in `percent`."""
    if custom_cost.mode == CustomCostMode.PERCENT:
        return {'percent': value}
    return {'value': value, 'currency': currency}


# -- Rules

def _require_current(model, field_name, record_id):
    """The season or ship to price. It must exist and not be archived."""
    record = model.objects.filter(id=record_id).first()
    name = model._meta.verbose_name
    if record is None or record.is_archived:
        message = f'No {name} with this id' if record is None else f'The {name} is archived'
        raise ValidationFailedError(errors=[{'field': field_name, 'message': message}])
    return record


def _lock_sailings(season, ship, sailing_ids) -> list:
    """
    The sailings to price: current sailings of the ship in the season. They stay locked until their prices are saved,
    so their season and ship can't change meanwhile (replace_sailing locks them too).
    """
    sailings = {sailing.id: sailing
                for sailing in Sailing.objects.select_for_update().filter(id__in=sailing_ids).order_by('id')}
    errors = []
    for sailing_id in sailing_ids:
        sailing = sailings.get(sailing_id)
        if sailing is None:
            errors.append({'field': 'sailing_ids', 'message': f'No sailing with id {sailing_id}'})
        elif (sailing.season_id, sailing.ship_id) != (season.id, ship.id):
            errors.append({'field': 'sailing_ids', 'message': f'{sailing_id} isn\'t a sailing of this ship in this '
                                                              f'season'})
        elif sailing.is_archived:
            errors.append({'field': 'sailing_ids', 'message': f'The sailing {sailing_id} is archived'})
    if errors:
        raise ValidationFailedError(detail='Some sailings can\'t be priced.', errors=errors)
    return list(sailings.values())


def _target_cabins(ship, *, category_id, deck, cabin_ids) -> list:
    """The ship's current cabins in the target. Each chosen cabin must be one of them, and there must be some."""
    cabins = list(cabins_matching(ship, category_id=category_id, deck=deck, cabin_ids=cabin_ids))
    unmatched = set(cabin_ids or []) - {cabin.id for cabin in cabins}
    if unmatched:
        raise ValidationFailedError(errors=[
            {'field': 'target.cabin_ids', 'message': f'{cabin_id} isn\'t a current cabin of the ship in the target'}
            for cabin_id in unmatched])
    if not cabins:
        raise ValidationFailedError(errors=[{'field': 'target',
                                             'message': 'No current cabin of the ship matches the target'}])
    return cabins


def _custom_costs(rows) -> list:
    """
    The catalogue's custom costs with their values, as (custom cost, value) pairs. Each must be active and listed
    once, and a percent cost's value is a fraction from 0 to 1.
    """
    catalogue = CustomCost.objects.in_bulk([row['custom_cost_id'] for row in rows])
    errors = []
    for index, row in enumerate(rows):
        custom_cost = catalogue.get(row['custom_cost_id'])
        if custom_cost is None or not custom_cost.is_active:
            errors.append({'field': f'custom_costs[{index}].custom_cost_id',
                           'message': 'No active custom cost with this id'})
        elif row['custom_cost_id'] in [earlier['custom_cost_id'] for earlier in rows[:index]]:
            errors.append({'field': f'custom_costs[{index}].custom_cost_id', 'message': 'Listed more than once'})
        elif custom_cost.mode == CustomCostMode.PERCENT and row['value'] > 1:
            errors.append({'field': f'custom_costs[{index}].value',
                           'message': 'A percent cost is a fraction from 0 to 1, e.g. 0.10 for 10%'})
    if errors:
        raise ValidationFailedError(detail='Some custom costs can\'t be applied.', errors=errors)
    return [(catalogue[row['custom_cost_id']], row['value']) for row in rows]
