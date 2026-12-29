from decimal import Decimal

from django.db import transaction

from catalogs.models import CancellationPolicy, CancellationPolicyTier
from common.enums import CancellationChargeType as ChargeType
from common.exceptions import ValidationFailedError
from common.services import update_instance
from pricing.services.engine import round_amount


@transaction.atomic
def create_cancellation_policy(*, tiers: list[dict], **fields) -> CancellationPolicy:
    policy = CancellationPolicy.objects.create(**fields)
    _create_tiers(policy, tiers)
    return policy


@transaction.atomic
def replace_cancellation_policy(policy: CancellationPolicy, *, tiers: list[dict], **fields) -> CancellationPolicy:
    """Replace the policy's fields and all of its tiers. If any tier is invalid, nothing changes."""
    policy.cancellationpolicytier_set.all().delete()
    _create_tiers(policy, tiers)
    return update_instance(policy, fields)


def _create_tiers(policy, tiers):
    CancellationPolicyTier.objects.bulk_create([CancellationPolicyTier(policy=policy, **tier) for tier in tiers])


# -- The tier engine (spec2 section 7)

def cancellation_charge(tiers, *, non_refundable, days_out, total, cos, services=Decimal(0)) -> dict:
    """
    The charge for cancelling `days_out` days before departure. The tier covering those days charges a share of the
    total, a share of the cost of sale, or a fixed amount; a non-refundable policy adds the services in full
    (spec.html 7: "NR + 10% of total"); the charge is limited to [0, total].

    It reads nothing: `tiers` are dicts with min_days, max_days, charge_type and value, and the amounts are in the
    booking's currency (a fixed amount too). Bookings pass the tiers they were sold with; the catalogue preview passes
    the policy's current ones.
    """
    tier = _tier_for(tiers, days_out)
    value = Decimal(str(tier['value']))
    tier_charge = {
        ChargeType.PERCENT_TOTAL: total * value,
        ChargeType.PERCENT_COS: cos * value,
        ChargeType.FIXED_AMOUNT: value,
    }[tier['charge_type']]
    services = services if non_refundable else Decimal(0)
    charge = round_amount(tier_charge + services)
    limited = min(max(charge, Decimal(0)), total)
    return {
        'tier': tier,
        'tier_charge': round_amount(tier_charge),
        'non_refundable_services': round_amount(services),
        'charge': round_amount(limited),
        'clamped': limited != charge,
    }


def quote_cancellation_charge(policy: CancellationPolicy, *, departure_date, today, currency: str, total: Decimal,
                              cos: Decimal, services: Decimal = Decimal(0)) -> dict:
    """
    Estimate the charge for cancelling under `policy` before any booking exists: the days from `today` to departure
    select the tier. `total` (the sale price), `cos` (the cost of sale) and `services` are in `currency`.
    """
    days_out = (departure_date - today).days
    tiers = list(policy.cancellationpolicytier_set.values('id', 'min_days', 'max_days', 'charge_type', 'value'))
    charged = cancellation_charge(tiers, non_refundable=policy.non_refundable, days_out=days_out, total=total,
                                  cos=cos, services=services)
    charge = {'amount': charged['charge'], 'currency': currency}
    return {'days_out': days_out, 'tier': charged['tier'], 'charge': charge}


def _tier_for(tiers, days_out) -> dict:
    """
    The tier covering `days_out`. The highest tier also covers every day beyond it, as spec.html 7's top tier
    (">120 days") does, so a booking made further ahead than the policy's last tier can still be cancelled.
    """
    for tier in tiers:
        if tier['min_days'] <= days_out <= tier['max_days']:
            return tier
    highest = max(tiers, key=lambda tier: tier['max_days'])
    if days_out > highest['max_days']:
        return highest
    raise ValidationFailedError(
        detail=f'No tier of this policy covers {days_out} days before departure.',
        errors=[{'field': 'departure_date', 'message': 'No tier covers this many days before departure'}],
    )
