"""
The pricing engine: a cabin's price on a sailing, in the spec's order of operations (spec.html §6, spec2 §5):

1. Base per passenger × occupancy (2 passengers, or the single multiplier)
2. Custom costs (fixed or percent; per cabin or per passenger)
3. Cost of sale (CoS), rounded
4. Margin (B2B or B2C) → rack price
5. Discount, if any → proposed sale
6. Floor check (minimum margin by channel) → final sale
7. Display in the chosen FX mode

This module only calculates with what it is given: it reads no database, clock or setting. Its inputs are rows (saved
or unsaved) and plain values, so callers load them and tests build them without a database.
"""
import uuid
from collections import Counter
from dataclasses import dataclass, replace
from decimal import ROUND_HALF_UP, Decimal
from typing import List, Optional, Tuple

from common.enums import CustomCostAppliesTo, CustomCostMode, DiscountKind, Occupancy, PricingStatus, SalesChannel
from common.exceptions import ValidationFailedError
from pricing.models import CabinCostCustom

CHANNELS = (SalesChannel.B2B, SalesChannel.B2C)  # the channels a price is for; `both` is only a discount's channel
COUNTED = {PricingStatus.PRICED, PricingStatus.REVIEW, PricingStatus.OVERRIDDEN}  # in G5 totals; not unpriced, archived


@dataclass(frozen=True)
class AppliedDiscount:
    """The discount a channel's price was given. A fixed discount's value is an amount in the price's currency."""
    discount_id: uuid.UUID
    name: str
    kind: DiscountKind
    value: Decimal


@dataclass(frozen=True)
class SalePrice:
    """Steps 3 to 6 for one occupancy and channel. Amounts are in the cabin price's currency, to 4 decimal places."""
    occupancy: Occupancy
    channel: SalesChannel
    cos: Decimal
    margin: Decimal
    rack: Decimal
    discount: Optional[AppliedDiscount]
    proposed: Decimal
    floor: Decimal
    floor_price: Decimal
    final: Decimal

    @property
    def floor_applied(self) -> bool:
        """The floor set the final sale, because the proposed sale was below it."""
        return self.floor_price > self.proposed


@dataclass(frozen=True)
class CabinPrice:
    """
    A cabin's price on a sailing (the requirements' Pricing_Result): its base, its custom cost lines and its four sale
    prices, all in `currency`.
    """
    currency: str
    base_per_pax: Decimal
    single_multiplier: Decimal
    custom_costs: Tuple[dict, ...]  # custom_cost_line() dicts: id, label, mode, applies_to, value, currency, amounts
    sales: Tuple[SalePrice, ...]    # 2-pax B2B, 2-pax B2C, single B2B, single B2C

    def sale(self, occupancy, channel) -> SalePrice:
        """The sale price for one occupancy and channel."""
        return next(sale for sale in self.sales if (sale.occupancy, sale.channel) == (occupancy, channel))


def round_amount(amount: Decimal) -> Decimal:
    """Amounts are calculated to 4 decimal places, rounding half up (fields.html shared notes)."""
    return amount.quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)


def round_display(amount) -> Decimal:
    """Amounts are shown to exactly 2 decimal places, rounding half up; no calculation step uses this (Req 2.3)."""
    return Decimal(amount).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def cost_of_sale(price, custom_costs, occupancy: Occupancy) -> Decimal:
    """CoS = base × occupancy + custom costs (spec section 6), where the occupancy is 2 or the single multiplier."""
    base = price.base_per_pax * _base_multiple(price, occupancy)
    return round_amount(base + sum(custom_cost_amount(custom, price, occupancy) for custom in custom_costs))


def custom_cost_amount(custom: CabinCostCustom, price, occupancy: Occupancy) -> Decimal:
    """
    What one custom cost adds to the cabin's cost: a fixed amount per cabin or per passenger, or a percentage of the
    base the passengers pay.
    """
    cost = custom.custom_cost
    if cost.mode == CustomCostMode.PERCENT:
        return custom.percent * price.base_per_pax * _base_multiple(price, occupancy)
    if cost.applies_to == CustomCostAppliesTo.PER_PAX:
        return custom.value * (2 if occupancy == Occupancy.TWO_PAX else 1)
    return custom.value


def custom_cost_line(custom, price):
    """One custom cost of the cabin as the drill-down shows it, with what it adds for each occupancy."""
    cost = custom.custom_cost
    return {
        'custom_cost_id': cost.id,
        'label': cost.label,
        'mode': cost.mode,
        'applies_to': cost.applies_to,
        'value': custom.percent if cost.mode == CustomCostMode.PERCENT else custom.value,
        'currency': custom.currency,
        'amounts': {'two_pax': round_amount(custom_cost_amount(custom, price, Occupancy.TWO_PAX)),
                    'single': round_amount(custom_cost_amount(custom, price, Occupancy.SINGLE))},
    }


def price_cabin(price, custom_costs, *, margins, floors, discounts) -> Optional[CabinPrice]:
    """
    Steps 1 to 6 for both occupancies and both channels. `margins` and `floors` are fractions and `discounts` rows (or
    None) by channel. A cabin without a price has no sale prices: returns None.
    """
    if price is None:
        return None
    _require_valid(price, margins, floors, discounts)
    sales = tuple(
        sale_price(cost_of_sale(price, custom_costs, occupancy), occupancy, channel,
                   margin=margins[channel], floor=floors[channel], discount=_applied(discounts[channel]))
        for occupancy in (Occupancy.TWO_PAX, Occupancy.SINGLE) for channel in CHANNELS)
    return CabinPrice(currency=price.currency, base_per_pax=price.base_per_pax,
                      single_multiplier=price.single_multiplier,
                      custom_costs=tuple(custom_cost_line(custom, price) for custom in custom_costs), sales=sales)


def sale_price(cos, occupancy, channel, *, margin, floor, discount) -> SalePrice:
    """Steps 4 to 6: the rack price, the discount, and the floor, each rounded from the step before."""
    rack = round_amount(cos * (1 + margin))
    proposed = after_discount(rack, discount)
    floor_price = round_amount(cos * (1 + floor))
    # max() keeps the proposed sale when the two are equal (Req 1.5).
    return SalePrice(occupancy, channel, cos=cos, margin=margin, rack=rack, discount=discount, proposed=proposed,
                     floor=floor, floor_price=floor_price, final=max(proposed, floor_price))


def after_discount(rack, discount) -> Decimal:
    """Step 5: a percent discount takes its fraction off, and a fixed one its amount, never below 0."""
    if discount is None:
        return rack
    if discount.kind == DiscountKind.PERCENT:
        return round_amount(rack * (1 - discount.value))
    return round_amount(max(rack - discount.value, Decimal(0)))


def convert(price: CabinPrice, *, rate: Decimal, currency: str) -> CabinPrice:
    """
    Step 7: the price shown in another currency, every amount × the rate (Req 7.2). Margins, floors, the single
    multiplier and percent values are fractions, so they stay as they are, and so does each custom cost line's stored
    `value` and `currency`. Returns a new CabinPrice and leaves `price` unchanged (Req 7.9).
    """
    def money(amount):
        """The amount × the rate as given, then rounded to 4 places (Req 2.2)."""
        return round_amount(amount * rate)

    custom_costs = tuple({**line, 'amounts': {key: money(amount) for key, amount in line['amounts'].items()}}
                         for line in price.custom_costs)
    return replace(price, currency=currency, base_per_pax=money(price.base_per_pax), custom_costs=custom_costs,
                   sales=tuple(_convert_sale(sale, money) for sale in price.sales))


def price_totals(lines, display_currency=None) -> dict:
    """
    G5 totals for both occupancies: the cost of sale and the B2B and B2C final sales of the counted lines, one amount
    per currency, ordered by currency code. With a display currency there is exactly one amount, 0 when nothing counts.
    Reads only each line's `status` and `shown` (Req 12.5).
    """
    shown = [line['shown'] for line in lines if line['status'] in COUNTED]
    # The CoS is the same for both channels, so it is read from B2B.
    return {key: {'cos': _sums(shown, occupancy, SalesChannel.B2B, 'cos', display_currency),
                  'sales_b2b': _sums(shown, occupancy, SalesChannel.B2B, 'final', display_currency),
                  'sales_b2c': _sums(shown, occupancy, SalesChannel.B2C, 'final', display_currency)}
            for key, occupancy in [('two_pax', Occupancy.TWO_PAX), ('single', Occupancy.SINGLE)]}


def coverage(lines) -> dict:
    """How many lines have each pricing status, and how many there are (G1 coverage). Reads only each `status`."""
    counts = Counter(line['status'] for line in lines)
    return {'cabins_total': len(lines), **{status.value: counts[status] for status in PricingStatus}}


# -- Helpers

def _sums(prices, occupancy, channel, step, display_currency) -> List[dict]:
    """
    One step's amounts added up per currency, ordered by code, starting from 0.0000 in the display currency if there
    is one. The amounts have 4 places, so their sum does too, and it isn't rounded (Req 2.6, 12.3).
    """
    sums = {display_currency: Decimal('0.0000')} if display_currency else {}
    for price in prices:
        amount = getattr(price.sale(occupancy, channel), step)
        sums[price.currency] = sums.get(price.currency, Decimal('0.0000')) + amount
    return [{'amount': amount, 'currency': currency} for currency, amount in sorted(sums.items())]


def _convert_sale(sale, money) -> SalePrice:
    """One sale price converted with `money`: its amounts and a fixed discount's value, not its margin or floor."""
    discount = sale.discount
    if discount is not None and discount.kind == DiscountKind.FIXED:
        discount = replace(discount, value=money(discount.value))
    return replace(sale, cos=money(sale.cos), rack=money(sale.rack), discount=discount, proposed=money(sale.proposed),
                   floor_price=money(sale.floor_price), final=money(sale.final))


def _require_valid(price, margins, floors, discounts):
    """Raise ValidationFailedError naming each input that can't be priced with (Req 1.12, 4.7)."""
    errors = []
    if price.base_per_pax < 0:
        errors.append({'field': 'base_per_pax', 'message': 'May not be below 0'})
    if price.single_multiplier < 1:
        errors.append({'field': 'single_multiplier', 'message': 'May not be below 1.0'})
    for channel in CHANNELS:
        if margins[channel] < 0:
            errors.append({'field': f'margin_{channel.value}', 'message': 'May not be below 0'})
        if floors[channel] < 0:
            errors.append({'field': f'floor_{channel.value}', 'message': 'May not be below 0'})
        problem = _discount_problem(discounts[channel])
        if problem:
            errors.append({'field': f'discount_{channel.value}.value', 'message': problem})
    if errors:
        raise ValidationFailedError(detail='The cabin can\'t be priced with these values.', errors=errors)


def _discount_problem(discount) -> Optional[str]:
    """Why the discount's value can't be applied, or None: a percent is a fraction from 0 to 1, a fixed amount ≥ 0."""
    if discount is None:
        return None
    if discount.kind == DiscountKind.PERCENT and not 0 <= discount.value <= 1:
        return 'A percent discount is a fraction from 0 to 1, e.g. 0.20 for 20%'
    if discount.kind == DiscountKind.FIXED and discount.value < 0:
        return 'A fixed discount may not be below 0'
    return None


def _applied(discount) -> Optional[AppliedDiscount]:
    """The discount row as the price records it, or None when the channel has no discount."""
    if discount is None:
        return None
    return AppliedDiscount(discount_id=discount.id, name=discount.name, kind=DiscountKind(discount.kind),
                           value=discount.value)


def _base_multiple(price, occupancy):
    """How many times the base per passenger is paid: twice for two passengers, the multiplier for a single."""
    return 2 if occupancy == Occupancy.TWO_PAX else price.single_multiplier
