"""
A cabin's price on a sailing, read from the database for a whole scope in a fixed number of queries and calculated by
the engine.

A cabin's price (base per passenger, currency and single multiplier) is its override's if it has one (G3), otherwise
its bulk set's (G2). `price_cabins` loads everything the engine needs for a set of sailings and cabins at once, prices
each sailing × cabin as a line, and converts the lines when a display currency is asked for. Every view and the
drill-down price through it, so their numbers agree.
"""
from collections import defaultdict

from django.utils import timezone

from catalogs.services.fx import fx_info, rates_to
from common.enums import FXMode, Occupancy, PriceSource, PricingStatus, SalesChannel
from common.exceptions import NotFoundError
from pricing.models import DEFAULT_FLOORS, CabinCost, CabinCostCustom, CabinCostOverride, SeasonShipCost, ShipCustomCost
from pricing.services import engine
from pricing.services.discounts_in_force import discount_candidates, discount_in_force
from pricing.services.engine import CHANNELS
from pricing.services.sailing_margins import margins_in_force


def price_cabins(ship, sailings, cabins, *, moment, fx_mode, display_currency=None) -> dict:
    """
    Price each of the ship's `cabins` on each of its `sailings` at `moment`, in the order given. Returns the lines and
    the FX information. Raises FXRateMissingError if a price can't be shown in the display currency.
    """
    rows = {'sailing__in': sailings, 'cabin__in': cabins}
    bulk_sets = {(row.sailing_id, row.cabin_id): row.season_ship_cost
                 for row in CabinCost.objects.filter(**rows).select_related('season_ship_cost')}
    overrides = {(row.sailing_id, row.cabin_id): row for row in CabinCostOverride.objects.filter(**rows)}
    custom_costs = _by_cabin(CabinCostCustom.objects.filter(**rows).select_related('custom_cost')
                             .order_by('custom_cost__label'))
    margins = margins_in_force(sailings)
    candidates = discount_candidates(sailings, cabins, moment)
    checks = _review_checks(ship)

    lines = [_line(sailing, cabin, bulk_sets.get((sailing.id, cabin.id)), overrides.get((sailing.id, cabin.id)),
                   custom_costs.get((sailing.id, cabin.id), []), margins=margins[sailing.id],
                   candidates=candidates, checks=checks)
             for sailing in sailings for cabin in cabins]

    currencies = {line['pricing'].currency for line in lines if line['pricing']}
    rates = rates_to(display_currency, currencies, fx_mode=fx_mode, moment=moment) if display_currency else {}
    return {'lines': [_shown(line, rates) for line in lines], 'fx': fx_info(fx_mode, display_currency, rates.values())}


def price_cabin(sailing, cabin, *, moment, fx_mode, display_currency=None) -> dict:
    """One cabin's line on the sailing, with the FX information, priced as the pricing views price it (Req 8.7)."""
    _require_on_ship(sailing, cabin)
    priced = price_cabins(sailing.ship, [sailing], [cabin], moment=moment, fx_mode=fx_mode,
                          display_currency=display_currency)
    return {**priced['lines'][0], 'fx': priced['fx']}


def cabin_cost(sailing, cabin) -> dict:
    """The cabin's cost on the sailing, priced now in its own currency: what a per-cabin override edit returns."""
    return price_cabin(sailing, cabin, moment=timezone.now(), fx_mode=FXMode.MANUAL)


def bulk_set_of(sailing, cabin):
    """The bulk set that prices the cabin on the sailing, or None."""
    return SeasonShipCost.objects.filter(cabincost__sailing=sailing, cabincost__cabin=cabin).first()


# -- Helpers

def _line(sailing, cabin, bulk_set, override, custom_costs, *, margins, candidates, checks) -> dict:
    """One cabin on one sailing: where its price comes from, its status, and its price from the engine."""
    price = override or bulk_set
    review_reasons = _review_reasons(cabin, bulk_set, override, custom_costs, checks=checks) if price else []
    pricing = _price(sailing, cabin, price, custom_costs, margins, candidates)
    return {
        'sailing_id': sailing.id,
        'cabin_id': cabin.id,
        'cabin': cabin,
        'status': _status(sailing, cabin, price, override, review_reasons),
        'review_reasons': review_reasons,
        'source': PriceSource.OVERRIDE if override else PriceSource.BULK if bulk_set else None,
        'price': price,
        'bulk_set': bulk_set,
        'override': override,
        # Custom costs are only set by bulk sets, so an unpriced cabin has none.
        'custom_costs': list(pricing.custom_costs) if pricing else [],
        'cos': _cos(pricing),
        'margins': margins,
        'pricing': pricing,
    }


def _price(sailing, cabin, price, custom_costs, margins, candidates):
    """The engine's price, with each channel's margin, its discount in force, and that discount's floor."""
    if price is None:
        return None  # an unpriced cabin has no sale price
    discounts = {channel: discount_in_force(candidates, sailing, cabin, channel, price.currency)
                 for channel in CHANNELS}
    return engine.price_cabin(
        price, custom_costs,
        margins={SalesChannel.B2B: margins['margin_b2b'], SalesChannel.B2C: margins['margin_b2c']},
        floors={channel: _floor(discounts[channel], channel) for channel in CHANNELS},
        discounts=discounts)


def _floor(discount, channel):
    """The discount's minimum margin for the channel, or the default floor when there's no discount (D2)."""
    if discount is None:
        return DEFAULT_FLOORS[channel]
    return discount.min_margin_b2b if channel == SalesChannel.B2B else discount.min_margin_b2c


def _shown(line, rates) -> dict:
    """The line with its price in the display currency (or its own, when none is asked for)."""
    pricing = line['pricing']
    rate = rates.get(pricing.currency) if pricing else None
    shown = engine.convert(pricing, rate=rate.rate, currency=rate.quote) if rate else pricing
    return {**line, 'rate': rate, 'shown': shown}


def _by_cabin(rows) -> dict:
    """Custom cost rows as lists by (sailing id, cabin id), each list in the order read."""
    grouped = defaultdict(list)
    for row in rows:
        grouped[(row.sailing_id, row.cabin_id)].append(row)
    return dict(grouped)


def _cos(pricing):
    """The cost of sale for each occupancy (the same for both channels, so read from B2B), or None when unpriced."""
    if pricing is None:
        return None
    return {'two_pax': pricing.sale(Occupancy.TWO_PAX, SalesChannel.B2B).cos,
            'single': pricing.sale(Occupancy.SINGLE, SalesChannel.B2B).cos}


def _require_on_ship(sailing, cabin):
    """Raise NotFoundError unless the cabin is on the sailing's ship (Req 8.10)."""
    if cabin.ship_id != sailing.ship_id:
        raise NotFoundError(detail='The cabin isn\'t on the sailing\'s ship.')


def _status(sailing, cabin, price, override, review_reasons):
    """The cabin's status colour (G5). The first that applies wins."""
    if sailing.is_archived or cabin.is_archived:
        return PricingStatus.ARCHIVED
    if price is None:
        return PricingStatus.UNPRICED
    if review_reasons:
        return PricingStatus.REVIEW
    if override:
        return PricingStatus.OVERRIDDEN
    return PricingStatus.PRICED


def _review_checks(ship) -> dict:
    """What `_review_reasons` compares against, read once per call: the ship's currencies and offered custom costs."""
    return {'currencies': set(ship.shipcurrency_set.values_list('currency', flat=True)),
            'offered': set(ShipCustomCost.objects.filter(ship=ship).values_list('custom_cost_id', flat=True))}


def _review_reasons(cabin, bulk_set, override, custom_costs, *, checks) -> list:
    """
    Why a priced cabin's price needs checking (⚠ Review). The spec names the status without saying what causes it;
    these are the cases where something the price depends on has changed since it was set.
    """
    price = override or bulk_set
    reasons = []
    if bulk_set and not (bulk_set.category_id in (None, cabin.category_id) and bulk_set.deck in (None, cabin.deck)):
        reasons.append('The cabin is no longer in the category or deck its bulk price was set for')
    if price.currency not in checks['currencies']:
        reasons.append(f'{price.currency} is no longer one of the ship\'s currencies')
    for custom in custom_costs:
        cost = custom.custom_cost
        if not cost.is_active:
            reasons.append(f'{cost.label} is inactive')
        elif cost.id not in checks['offered']:
            reasons.append(f'{cost.label} is no longer offered for the ship')
        if custom.currency not in (None, price.currency):
            reasons.append(f'{cost.label} is in {custom.currency}, but the price is in {price.currency}')
    if override and bulk_set and bulk_set.created_at > override.updated_at:
        reasons.append('The bulk price was set again after the override was saved')
    return reasons
