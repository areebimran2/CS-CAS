"""
Discounts and flash sales (spec J): a percentage or amount off the rack price of the cabins in a scope, for a channel,
during a window.

The window decides: the pricing engine applies a discount from the second it starts until it ends, and
Discount.current_status reports the same. The minute-by-minute sweep (update_statuses) records each start and end,
and announces it to Sales and, in real time, to everyone; warn_expiring warns shortly before the end. Activating and
deactivating move the window to now, so the times always show when the discount really ran.
"""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from catalogs.models import CabinCategory
from common import realtime, redis
from common.enums import DiscountStatus, DiscountTargetKind
from common.exceptions import DiscountActiveError, DiscountEndedError, ValidationFailedError
from common.services import update_instance
from discounts import tasks
from discounts.models import Discount, DiscountTarget, status_is
from discounts.services.announcements import ENDED, STARTED
from seasons_sailings.models import Sailing
from ships_cabins.models import Cabin

# What a running discount's edit may change: Sales may already have quoted its other terms.
CHANGEABLE_WHILE_RUNNING = {'name', 'ends_at'}

# The real-time events of a discount's start and end (docs/realtime.md), and how long before its end it warns.
REALTIME_EVENTS = {STARTED: 'discount.activated', ENDED: 'discount.deactivated'}
EXPIRING_SOON = timedelta(minutes=15)

# The records each scope list names, and which of them can still be chosen.
SCOPE = {
    DiscountTargetKind.SAILING: (Sailing, {'is_archived': False}),
    DiscountTargetKind.CATEGORY: (CabinCategory, {'is_active': True}),
    DiscountTargetKind.CABIN: (Cabin, {'is_archived': False}),
}


@transaction.atomic
def create_discount(*, user, scope, **fields) -> Discount:
    """A scheduled discount. One starting now or earlier applies at once, and the sweep announces it."""
    _require_future_end(fields['ends_at'])
    discount = Discount.objects.create(created_by=user, status=DiscountStatus.SCHEDULED, **fields)
    _set_scope(discount, scope)
    return discount


@transaction.atomic
def replace_discount(discount: Discount, *, scope, **fields) -> Discount:
    """
    Replace the discount's terms and scope. Before it starts anything can change; while it runs, only its name and
    end, so it can be extended or shortened.
    """
    discount = _lock_open(discount)
    if discount.current_status == DiscountStatus.ACTIVE:
        _require_terms_kept(discount, fields, scope)
    _require_future_end(fields['ends_at'])
    _set_scope(discount, scope)
    return update_instance(discount, fields)


@transaction.atomic
def activate_discount(discount: Discount, *, user) -> Discount:
    """Start a scheduled discount now, and announce it. One already running is left as it is."""
    discount = _lock_open(discount)
    if discount.current_status == DiscountStatus.ACTIVE:
        return discount
    discount = update_instance(discount, {'starts_at': _now(), 'status': DiscountStatus.ACTIVE})
    _announce(discount, STARTED, by=user)
    return discount


@transaction.atomic
def deactivate_discount(discount: Discount, *, user) -> Discount:
    """
    Cancel a discount. One that is running ends now; Sales hear it has stopped if they were told it started. One that
    hasn't started is cancelled quietly.
    """
    discount = _lock_open(discount)
    was_announced = discount.status == DiscountStatus.ACTIVE
    changes = {'status': DiscountStatus.CANCELLED}
    if discount.current_status == DiscountStatus.ACTIVE:
        changes['ends_at'] = _now()
    discount = update_instance(discount, changes)
    if was_announced:
        _announce(discount, ENDED, by=user)
    return discount


# -- The minute-by-minute sweep (discounts/tasks.py)

@transaction.atomic
def update_statuses() -> int:
    """
    Record the discounts whose window has started or ended (spec2 8: "Background worker toggles status at
    starts_at/ends_at"), and announce them. One that ended before it was announced as started ends quietly.
    """
    now = timezone.now()
    starting = list(Discount.objects.select_for_update(skip_locked=True)
                    .filter(status=DiscountStatus.SCHEDULED, starts_at__lte=now, ends_at__gt=now))
    ending = list(Discount.objects.select_for_update(skip_locked=True)
                  .filter(status__in=[DiscountStatus.SCHEDULED, DiscountStatus.ACTIVE], ends_at__lte=now))
    started_before = [discount for discount in ending if discount.status == DiscountStatus.ACTIVE]

    Discount.objects.filter(id__in=[discount.id for discount in starting]).update(status=DiscountStatus.ACTIVE)
    Discount.objects.filter(id__in=[discount.id for discount in ending]).update(status=DiscountStatus.ENDED)
    for discount in starting:
        _announce(discount, STARTED)
    for discount in started_before:
        _announce(discount, ENDED)
    return len(starting) + len(ending)


def warn_expiring() -> None:
    """
    Tell everyone in real time when a running discount has EXPIRING_SOON left (discount.expiring), once. Moving its end
    later gives a new warning before the new end.
    """
    now = timezone.now()
    for discount in Discount.objects.filter(status_is(DiscountStatus.ACTIVE, now), ends_at__lte=now + EXPIRING_SOON):
        if redis.once(f'discount-expiring:{discount.id}:{discount.ends_at.isoformat()}', within=EXPIRING_SOON):
            realtime.publish('discount.expiring', [realtime.COMPANY], _event_data(discount))


# -- Rules

def _lock_open(discount) -> Discount:
    """The discount, locked until the transaction ends. It must not have ended or been cancelled (409)."""
    discount = Discount.objects.select_for_update().get(pk=discount.pk)
    if discount.current_status in (DiscountStatus.ENDED, DiscountStatus.CANCELLED):
        raise DiscountEndedError(detail=f'The discount has {discount.current_status}.')
    return discount


def _require_terms_kept(discount, fields, scope) -> None:
    """Ensure a running discount's edit changes only its name and end."""
    changed = sorted(name for name, value in fields.items()
                     if name not in CHANGEABLE_WHILE_RUNNING and getattr(discount, name) != value)
    if _scope_sets(scope) != _scope_sets(discount.scope):
        changed.append('scope')
    if changed:
        raise DiscountActiveError(
            detail='Only the name and end of a running discount can change. Deactivate it and create a new one.',
            errors=[{'field': name, 'message': 'Can\'t change while the discount is running'} for name in changed])


def _require_future_end(ends_at) -> None:
    if ends_at <= timezone.now():
        raise ValidationFailedError(errors=[{'field': 'ends_at', 'message': 'Must be in the future'}])


# -- Scope

def _set_scope(discount, scope) -> None:
    """Replace the discount's targets with the scope's sailings, categories and cabins, each one current."""
    _require_current(scope)
    discount.discounttarget_set.all().delete()
    DiscountTarget.objects.bulk_create([
        DiscountTarget(discount=discount, target_kind=kind, **{f'{kind}_id': record_id})
        for kind in SCOPE for record_id in dict.fromkeys(scope[f'{kind}_ids'])])  # repeated ids once


def _require_current(scope) -> None:
    """Ensure each id in the scope names a current sailing, active category or current cabin."""
    errors = []
    for kind, (model, current) in SCOPE.items():
        ids = scope[f'{kind}_ids']
        usable = set(model.objects.filter(id__in=ids, **current).values_list('id', flat=True))
        errors += [{'field': f'scope.{kind}_ids[{index}]', 'message': f'No current {kind} with this id'}
                   for index, record_id in enumerate(ids) if record_id not in usable]
    if errors:
        raise ValidationFailedError(detail='Some of the scope can\'t be discounted.', errors=errors)


def _scope_sets(scope) -> dict:
    return {name: set(ids) for name, ids in scope.items()}


def _now():
    """Now, to the second: discount times are kept to the second (see DiscountIn)."""
    return timezone.now().replace(microsecond=0)


def _announce(discount, event, *, by=None) -> None:
    """After the change commits, tell everyone in real time, and email Sales (the worker sends it)."""
    realtime.publish(REALTIME_EVENTS[event], [realtime.COMPANY], _event_data(discount), by=by)
    transaction.on_commit(lambda: tasks.announce_discount.delay(str(discount.id), event))


def _event_data(discount) -> dict:
    return {'discount_id': discount.id, 'name': discount.name, 'starts_at': discount.starts_at,
            'ends_at': discount.ends_at}
