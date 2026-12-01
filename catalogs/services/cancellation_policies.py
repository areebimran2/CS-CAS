from decimal import Decimal

from django.db import transaction

from catalogs.models import CancellationPolicy, CancellationPolicyTier
from common.enums import CancellationChargeType as ChargeType
from common.exceptions import ValidationFailedError
from common.services import update_instance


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


def quote_cancellation_charge(policy: CancellationPolicy, *, departure_date, today, currency: str, total: Decimal,
                              cos: Decimal) -> dict:
    """
    Estimates the charge for cancelling under `policy` before any booking exists: the days from `today` to departure
    select the tier, and the tier's charge type decides the amount, which is limited to `total`. `total` (the sale
    price) and `cos` (the cost of sale) are in `currency`. Returns the days out, the tier and the charge.
    """
    days_out = (departure_date - today).days

    tier = CancellationPolicyTier.objects.filter(
        policy=policy,
        min_days__lte=days_out,
        max_days__gte=days_out
    ).order_by('-min_days').first()

    if tier is None:
        raise ValidationFailedError(
            detail=f'No tier of this policy covers {days_out} days before departure.',
            errors=[{'field': 'departure_date', 'message': 'No tier covers this many days before departure'}],
        )

    if tier.charge_type == ChargeType.PERCENT_TOTAL:
        charge = total * tier.value
    elif tier.charge_type == ChargeType.PERCENT_COS:
        charge = cos * tier.value
    else:  # a fixed amount, in the booking's currency
        charge = tier.value

    return {
        'days_out': days_out,
        'tier': tier,
        'charge': {'amount': max(Decimal(0), min(charge, total)), 'currency': currency},
    }

