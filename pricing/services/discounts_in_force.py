"""
Choosing the one discount in force for a cabin on a sailing (spec2 §8: a single applicable discount, no stacking).

- D4. Scope: a cabin on a sailing is in a discount's scope when it matches at least one target of every kind the
  discount has, so a sailing target plus a category target means that category on that sailing. A discount without
  targets covers nothing.
- D5. Precedence: the most specific discount wins (cabin > category > sailing, by the most specific kind it targets),
  then the latest `starts_at`, then the latest `created_at`, then the lowest id.
- D6. In force: status `scheduled` or `active` and `starts_at ≤ moment < ends_at`, so the time window decides even if
  the worker that switches statuses runs late. The channel must be the price's channel or `both`, and a fixed
  discount's currency the price's currency.

`discount_candidates` loads the discounts in force for a whole set of cabins at once (one query, plus one for their
targets). `discount_in_force` chooses among them without touching the database, and nothing here writes.
"""
from typing import List, Optional

from django.db.models import Prefetch, Q

from common.enums import DiscountStatus, DiscountTargetKind, SalesChannel
from common.exceptions import ValidationFailedError
from discounts.models import Discount
from pricing.services.engine import CHANNELS

SPECIFICITY = {DiscountTargetKind.SAILING: 1, DiscountTargetKind.CATEGORY: 2, DiscountTargetKind.CABIN: 3}


def discount_candidates(sailings, cabins, moment) -> List[Discount]:
    """
    The discounts in force at `moment` with a target on one of the sailings, the cabins or their categories (D6).
    Each has its targets in `.targets`.
    """
    category_ids = {cabin.category_id for cabin in cabins if cabin.category_id}
    return list(
        Discount.objects
        .filter(status__in=[DiscountStatus.SCHEDULED, DiscountStatus.ACTIVE], starts_at__lte=moment, ends_at__gt=moment)
        .filter(Q(discounttarget__sailing__in=sailings) | Q(discounttarget__cabin__in=cabins)
                | Q(discounttarget__category__in=category_ids))
        .distinct()
        .prefetch_related(Prefetch('discounttarget_set', to_attr='targets')))


def discount_in_force(candidates, sailing, cabin, channel, currency) -> Optional[Discount]:
    """
    The one candidate for the cabin on the sailing in this channel, or None when none applies. A fixed discount only
    applies to a price in its own currency.
    """
    _require_sale_channel(channel)
    applicable = [discount for discount in candidates
                  if discount.channel in (channel, SalesChannel.BOTH) and discount.currency in (None, currency)
                  and _in_scope(discount, sailing, cabin)]
    return max(applicable, key=_precedence, default=None)


def _require_sale_channel(channel):
    """Raise ValidationFailedError unless the channel is one a price is for (`b2b` or `b2c`)."""
    if channel not in CHANNELS:
        raise ValidationFailedError(errors=[{'field': 'channel', 'message': 'Must be b2b or b2c'}])


def _precedence(discount):
    """The sort key where the winner is largest: most specific, latest start, latest creation, lowest id (D5)."""
    specificity = max(SPECIFICITY[target.target_kind] for target in discount.targets)
    return specificity, discount.starts_at, discount.created_at, -discount.id.int


def _in_scope(discount, sailing, cabin) -> bool:
    """Whether the cabin on the sailing matches at least one target of every kind the discount has (D4)."""
    kinds = {target.target_kind for target in discount.targets}
    matched_kinds = {target.target_kind for target in discount.targets if _matches(target, sailing, cabin)}
    return bool(kinds) and matched_kinds == kinds


def _matches(target, sailing, cabin) -> bool:
    """Whether one target names the sailing, the cabin's current category or the cabin."""
    if target.target_kind == DiscountTargetKind.SAILING:
        return target.sailing_id == sailing.id
    if target.target_kind == DiscountTargetKind.CATEGORY:
        return cabin.category_id is not None and target.category_id == cabin.category_id
    return target.cabin_id == cabin.id
