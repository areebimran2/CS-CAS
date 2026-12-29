import itertools
from datetime import datetime, time
from typing import Dict, List

from dateutil.rrule import rrulestr
from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction
from django.db.backends.postgresql.psycopg_any import DateRange
from django.db.models import prefetch_related_objects

from common.dates import display_date
from common.enums import BookingStatus
from common.exceptions import InUseError, SailingOverlapError, ValidationFailedError
from common.services import delete_if_unused, model_names, referring_models, update_instance
from seasons_sailings.models import Sailing, Season, sailing_period
from ships_cabins.models import Ship

MAX_SAILINGS = 500  # per bulk create or generated list


def overlapping_sailings(sailing: Sailing):
    """The ship's other sailings that share a night with `sailing`."""
    nights = DateRange(sailing.departure_date, sailing.end_date, '[)')
    return (Sailing.objects.annotate(period=sailing_period())
            .filter(ship_id=sailing.ship_id, period__overlap=nights)
            .exclude(id=sailing.id).order_by('departure_date'))


def sailing_errors(sailing: Sailing, *, replacing: Sailing = None) -> List:
    """
    The field errors that stop a sailing from being saved (422), overlaps aside:
    - its season, ship, and route exist, and are current unless `replacing` (the sailing being edited) already had them;
    - it departs within its season. Ending after the season is only a warning (Sailing.ends_after_season);
    - its ship is assigned to its season.
    """
    errors = _reference_errors(sailing, replacing)
    season, ship = _related(sailing, 'season'), _related(sailing, 'ship')

    if season and not season.contains(sailing.departure_date):
        errors.append({'field': 'departure_date', 'message': (
            f'Departs outside the season ({display_date(season.start_date)} to {display_date(season.end_date)})')})
    if season and ship and ship not in season.ships.all():
        errors.append({'field': 'ship_id', 'message': 'The ship isn\'t assigned to this season'})
    return errors


def validate_sailing(*, season_id, ship_id, departure_date, nights, exclude_sailing_id=None) -> Dict:
    """
    What the form shows before saving: the overlaps, and whether the sailing fits its season.
    `exclude_sailing_id` is the sailing being edited.
    """
    season = _require_exists(Season, 'season_id', season_id)
    _require_exists(Ship, 'ship_id', ship_id)
    replacing = Sailing.objects.filter(id=exclude_sailing_id).first() if exclude_sailing_id else None
    proposed = Sailing(id=exclude_sailing_id, season=season, ship_id=ship_id, departure_date=departure_date,
                       nights=nights)

    overlaps = list(overlapping_sailings(proposed))
    errors = sailing_errors(proposed, replacing=replacing)
    return {
        'is_valid': not errors and not overlaps,
        'overlaps': [_overlap(proposed, other) for other in overlaps],
        'departs_outside_season': not season.contains(departure_date),
        'ship_not_in_season': not season.ships.filter(id=ship_id).exists(),
        'ends_after_season': proposed.ends_after_season,
    }


def generate_sailings(*, season_id, ship_id, first_departure, nights, rrule, route_ids) -> List:
    """
    Propose repeating sailings without saving them (spec D: "Optional RRULE to generate repeating sailings"): one for
    each date of the rule until the season ends, with the routes given in turn, so two routes alternate week by week.
    Each comes with its problems, so the client can drop weeks before sending the rest to create_sailings.
    """
    season = _require_exists(Season, 'season_id', season_id)
    routes = itertools.cycle(route_ids or [None])
    sailings = [Sailing(season=season, ship_id=ship_id, route_id=next(routes), departure_date=departure,
                        nights=nights)
                for departure in _departure_dates(rrule, first_departure, season.end_date)]

    return [{'season_id': season.id, 'ship_id': ship_id, 'route_id': sailing.route_id,
             'departure_date': sailing.departure_date, 'nights': nights, 'end_date': sailing.end_date,
             'ends_after_season': sailing.ends_after_season, 'problems': problems}
            for sailing, problems in zip(sailings, _errors_by_row(sailings))]


# -- Writes

@transaction.atomic
def create_sailing(**fields) -> Sailing:
    sailing = Sailing(**fields)
    _lock_seasons([sailing.season_id])
    _require_valid(sailing)
    sailing.save()
    return sailing


@transaction.atomic
def create_sailings(rows: List) -> List:
    """
    Create many sailings at once, or none: every problem in every row is reported together, with the row's position,
    before anything is saved.
    """
    sailings = [Sailing(**row) for row in rows]
    _lock_seasons({sailing.season_id for sailing in sailings})

    errors = [{'field': f'sailings[{row}].{error["field"]}', 'message': error['message']}
              for row, row_errors in enumerate(_errors_by_row(sailings))
              for error in row_errors]
    if errors:
        raise ValidationFailedError(detail='No sailings were created.', errors=errors)
    return Sailing.objects.bulk_create(sailings)


@transaction.atomic
def replace_sailing(sailing: Sailing, **fields) -> Sailing:
    """
    Replace the sailing's season, ship, route, departure, and nights. Once other records refer to the sailing, its
    season and ship are fixed, and while it has active holds or bookings so are its dates.
    """
    # Locked so no hold or booking can be made while the edit checks for them (holds and bookings lock it too).
    sailing = Sailing.objects.select_for_update().get(pk=sailing.pk)
    proposed = Sailing(id=sailing.id, **fields)
    _lock_seasons([proposed.season_id])

    _require_season_and_ship_kept(sailing, proposed)
    _require_dates_kept(sailing, proposed)
    _require_valid(proposed, replacing=sailing)
    return update_instance(sailing, fields)


@transaction.atomic
def set_sailing_archived(sailing: Sailing, archived: bool) -> Sailing:
    """Archive or restore a sailing. Its pricing, holds, and bookings are kept."""
    return update_instance(sailing, {'is_archived': archived})


@transaction.atomic
def delete_sailing(sailing: Sailing) -> None:
    """Delete a sailing that nothing refers to (pricing, margins, discounts, holds, or bookings)."""
    delete_if_unused(sailing)


# -- Rules

def _require_valid(sailing, *, replacing=None):
    """Ensure a single sailing can be saved: invalid fields are 422, and an overlap is 409 SAILING_OVERLAP."""
    if errors := sailing_errors(sailing, replacing=replacing):
        raise ValidationFailedError(errors=errors)
    if overlaps := list(overlapping_sailings(sailing)):
        raise SailingOverlapError(detail='This ship already has a sailing that overlaps those dates.',
                                  errors=[_overlap_error(sailing, other) for other in overlaps])


def _require_season_and_ship_kept(sailing, proposed):
    """
    Ensure the season and ship stay once anything refers to the sailing: pricing, holds, and bookings name cabins of
    its ship, and its prices come from its season.
    """
    if (proposed.season_id, proposed.ship_id) == (sailing.season_id, sailing.ship_id):
        return
    if referring := referring_models(sailing):
        raise InUseError(detail=f'The sailing\'s season and ship can\'t change: it is referred to by '
                                f'{model_names(referring)}. Archive it and create a new sailing instead.')


def _require_dates_kept(sailing, proposed):
    """Ensure the departure and nights stay while the sailing has active holds or bookings, made for those dates."""
    if (proposed.departure_date, proposed.nights) == (sailing.departure_date, sailing.nights):
        return
    active = []
    if sailing.hold_set.live().exists():  # holds past their expiry no longer count
        active.append('holds')
    if sailing.booking_set.filter(status=BookingStatus.ACTIVE).exists():
        active.append('bookings')
    if active:
        raise InUseError(detail=f'The sailing\'s dates can\'t change while it has active {" and ".join(active)}.')


def _require_exists(model, field_name, record_id):
    """The record a check or preview is about. One that doesn't exist makes the request invalid (422)."""
    record = model.objects.filter(id=record_id).first()
    if record is None:
        raise ValidationFailedError(errors=[{'field': field_name,
                                             'message': f'No {model._meta.verbose_name} with this id'}])
    return record


# -- Helpers

def _lock_seasons(season_ids):
    """Lock the seasons, so their dates and ships can't change until the sailings are saved."""
    # list() runs the query, which takes the locks; the rows aren't needed. Locking in id order avoids deadlocks.
    list(Season.objects.select_for_update().filter(id__in=season_ids).order_by('id'))

def _errors_by_row(sailings) -> List:
    """
    For each sailing in a list, everything that stops it from being saved, overlaps included: with saved sailings,
    and with the rows before it.
    """
    # Load every row's season (with its ships), ship and route in four queries, rather than a few per row.
    prefetch_related_objects(sailings, 'season__ships', 'ship', 'route')

    errors_by_row = []
    for row, sailing in enumerate(sailings):
        errors = sailing_errors(sailing)
        errors += [_overlap_error(sailing, other) for other in overlapping_sailings(sailing)]
        errors += [{'field': 'departure_date', 'message': f'Overlaps sailings[{earlier}] in this list'}
                   for earlier in range(row) if sailing.overlaps(sailings[earlier])]
        errors_by_row.append(errors)
    return errors_by_row


def _reference_errors(sailing, replacing) -> list:
    """The season, ship, and route must exist, and be current unless the sailing being edited already had them."""
    errors = []
    for name in ['season', 'ship', 'route']:
        record_id = getattr(sailing, f'{name}_id')
        if record_id is None:  # only the route is optional
            continue
        record = _related(sailing, name)
        if record is None:
            errors.append({'field': f'{name}_id', 'message': f'No {name} with this id'})
        elif record.is_archived and record_id != getattr(replacing, f'{name}_id', None):
            errors.append({'field': f'{name}_id', 'message': f'The {name} is archived'})
    return errors


def _related(sailing, name):
    """The sailing's season, ship or route, or None if there's none with its id."""
    try:
        return getattr(sailing, name)
    except ObjectDoesNotExist:
        return None


def _departure_dates(rrule, first_departure, last_day) -> List:
    """The dates of an RFC 5545 recurrence rule, from `first_departure` until `last_day`."""
    try:
        moments = rrulestr(rrule, dtstart=datetime.combine(first_departure, time.min))
    except (ValueError, TypeError) as exc:
        raise ValidationFailedError(errors=[{'field': 'rrule', 'message': f'Not a valid RRULE: {exc}'}])

    dates = []
    for moment in moments:
        if moment.date() > last_day:
            break
        if len(dates) == MAX_SAILINGS:
            raise ValidationFailedError(errors=[{'field': 'rrule',
                                                 'message': f'Gives more than {MAX_SAILINGS} sailings'}])
        dates.append(moment.date())
    return dates


def _overlap(sailing, other) -> Dict:
    """An overlap as the form shows it."""
    first, last = sailing.shared_nights(other)
    return {'id': other.id, 'departure_date': other.departure_date, 'nights': other.nights,
            'overlap_start': first, 'overlap_end': last}


def _overlap_error(sailing, other) -> Dict:
    """An overlap as a field error."""
    first, last = sailing.shared_nights(other)
    return {'field': 'departure_date', 'message': (
        f'Overlaps the sailing departing {display_date(other.departure_date)} ({other.nights} nights), '
        f'from {display_date(first)} to {display_date(last)}')}
