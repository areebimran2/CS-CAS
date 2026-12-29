"""
The pricing views (spec G1, G5): the pricing lines and graph of a scope, its totals, and one cabin's drill-down. Each
view prices its scope once, at the moment the request arrives, with `costs.price_cabins`, and only shapes the lines
for its response.
"""
from django.utils import timezone

from catalogs.services.fx import fx_info
from common.enums import Occupancy, SalesChannel
from common.exceptions import ValidationFailedError
from pricing.services import costs, engine
from seasons_sailings.models import Sailing
from ships_cabins.models import Cabin

AMOUNT_KEYS = {Occupancy.TWO_PAX: 'two_pax', Occupancy.SINGLE: 'single'}  # a custom cost line's `amounts` keys


def pricing_lines(season, ship, sailing_ids, *, occupancy, fx_mode, display_currency) -> list:
    """Each cabin of the ship on each sailing in scope, for one occupancy, ordered by departure then cabin number."""
    priced = _price_scope(season, ship, sailing_ids, fx_mode=fx_mode, display_currency=display_currency)
    return [_line_out(line, occupancy, fx_mode, display_currency) for line in priced['lines']]


def pricing_graph(season, ship, sailing_ids, *, occupancy, fx_mode, display_currency) -> dict:
    """Every cell of the scope with its status and final sales, and the scope's coverage."""
    priced = _price_scope(season, ship, sailing_ids, fx_mode=fx_mode, display_currency=display_currency)
    return {'coverage': engine.coverage(priced['lines']), 'fx': priced['fx'],
            'cells': [_cell_out(line, occupancy) for line in priced['lines']]}


def pricing_totals(season, ship, sailing_ids, *, fx_mode, display_currency) -> dict:
    """The scope's G5 totals for both occupancies, with its coverage."""
    priced = _price_scope(season, ship, sailing_ids, fx_mode=fx_mode, display_currency=display_currency)
    return {'coverage': engine.coverage(priced['lines']), 'fx': priced['fx'],
            'totals': engine.price_totals(priced['lines'], display_currency)}


def cabin_pricing(sailing, cabin, *, fx_mode, display_currency) -> dict:
    """The drill-down: the cabin's cost as before, plus every step to the final sale, priced now."""
    line = costs.price_cabin(sailing, cabin, moment=timezone.now(), fx_mode=fx_mode, display_currency=display_currency)
    shown = line['shown']
    if shown is None:
        return {**line, 'currency': None, 'sales': [], 'margins': None, 'fx': None}
    return {**line, 'currency': shown.currency, 'sales': list(shown.sales)}


# -- Helpers

def _price_scope(season, ship, sailing_ids, *, fx_mode, display_currency) -> dict:
    """The scope's lines and FX information, priced now."""
    return costs.price_cabins(ship, _sailings(season, ship, sailing_ids), _cabins(ship), moment=timezone.now(),
                              fx_mode=fx_mode, display_currency=display_currency)


def _sailings(season, ship, sailing_ids) -> list:
    """The ship's sailings in the season, archived ones included, by departure: all of them, or the chosen ones."""
    sailings = list(Sailing.objects.filter(season=season, ship=ship).order_by('departure_date'))
    if not sailing_ids:
        return sailings
    chosen = set(sailing_ids)
    _require_in_scope(chosen, {sailing.id for sailing in sailings})
    return [sailing for sailing in sailings if sailing.id in chosen]


def _cabins(ship) -> list:
    """The ship's cabins, archived ones included, in natural number order (the column's collation)."""
    return list(Cabin.objects.filter(ship=ship).order_by('number'))


def _require_in_scope(chosen, in_scope):
    """Raise ValidationFailedError naming each chosen sailing id that isn't one of the scope's sailings."""
    outside = sorted(chosen - in_scope, key=str)
    if outside:
        raise ValidationFailedError(detail='Some sailings aren\'t in the scope.', errors=[
            {'field': 'sailing_id', 'message': f'{sailing_id} isn\'t a sailing of this ship in this season'}
            for sailing_id in outside])


def _line_out(line, occupancy, fx_mode, display_currency) -> dict:
    """A pricing line for one occupancy, with the FX information of the rate that converted it."""
    shown = line['shown']
    fx = fx_info(fx_mode, display_currency, [line['rate']] if line['rate'] else [])
    out = {'sailing_id': line['sailing_id'], 'cabin': line['cabin'], 'status': line['status'],
           'source': line['source'], 'fx': fx}
    if shown is None:
        return {**out, 'currency': None, 'base_per_pax': None, 'single_multiplier': None, 'custom_costs': [],
                'cos': None, 'b2b': None, 'b2c': None}
    b2b, b2c = shown.sale(occupancy, SalesChannel.B2B), shown.sale(occupancy, SalesChannel.B2C)
    return {**out, 'currency': shown.currency, 'base_per_pax': shown.base_per_pax,
            'single_multiplier': shown.single_multiplier,
            'custom_costs': [{'custom_cost_id': custom['custom_cost_id'], 'label': custom['label'],
                              'amount': custom['amounts'][AMOUNT_KEYS[occupancy]]} for custom in shown.custom_costs],
            'cos': b2b.cos, 'b2b': b2b, 'b2c': b2c}


def _cell_out(line, occupancy) -> dict:
    """A graph cell: where the cabin is, its status, and its B2B and B2C final sales for one occupancy."""
    shown, cabin = line['shown'], line['cabin']
    cell = {'sailing_id': line['sailing_id'], 'cabin_id': cabin.id, 'category_id': cabin.category_id,
            'deck': cabin.deck, 'status': line['status']}
    if shown is None:
        return {**cell, 'currency': None, 'final_b2b': None, 'final_b2c': None}
    return {**cell, 'currency': shown.currency, 'final_b2b': shown.sale(occupancy, SalesChannel.B2B).final,
            'final_b2c': shown.sale(occupancy, SalesChannel.B2C).final}
