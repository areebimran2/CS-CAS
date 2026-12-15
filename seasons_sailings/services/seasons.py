from datetime import timedelta

from django.db import transaction
from django.db.backends.postgresql.psycopg_any import DateRange
from django.db.models import Q

from common.dates import display_date
from common.exceptions import InUseError, SeasonOverlapError, ValidationFailedError
from common.services import delete_if_unused, update_instance
from seasons_sailings.models import Season, SeasonShip, season_period
from ships_cabins.models import Ship


def overlapping_seasons(season: Season):
    """
    The other seasons that share a day with `season` (which need not be saved), archived ones included: the rule is
    global (spec F1), and the database's seasons_no_overlap constraint applies it too.
    """
    days = DateRange(season.start_date, season.end_date + timedelta(days=1), '[)')
    return (Season.objects.annotate(period=season_period()).filter(period__overlap=days)
            .exclude(id=season.id).order_by('start_date'))


def validate_season(*, start_date, end_date, exclude_season_id=None) -> dict:
    """What the form shows before saving: the seasons these dates would overlap. `exclude_season_id` is being edited."""
    proposed = Season(id=exclude_season_id, start_date=start_date, end_date=end_date)
    overlaps = []
    for other in overlapping_seasons(proposed):
        first, last = proposed.shared_days(other)
        overlaps.append({'id': other.id, 'name': other.name, 'start_date': other.start_date,
                         'end_date': other.end_date, 'overlap_start': first, 'overlap_end': last})
    return {'is_valid': not overlaps, 'overlaps': overlaps}


@transaction.atomic
def create_season(*, ship_ids, **fields) -> Season:
    season = Season(**fields)
    _require_no_overlap(season)
    _require_current_ships(ship_ids)
    season.save()
    season.ships.set(ship_ids)
    return season


@transaction.atomic
def replace_season(season: Season, *, ship_ids, **fields) -> Season:
    """
    Replace the season's details and ships. Its sailings must still depart within its dates, and a ship that has
    sailings in it can't be removed.
    """
    # Locked so no sailing is added while its dates and ships are checked (sailing services lock it too).
    season = Season.objects.select_for_update().get(pk=season.pk)
    proposed = Season(id=season.id, **fields)
    _require_no_overlap(proposed)
    _require_sailings_within(season, proposed)

    assigned = set(season.ships.values_list('id', flat=True))
    _require_current_ships(set(ship_ids) - assigned)
    _require_no_sailings(season, assigned - set(ship_ids))

    season.ships.set(ship_ids)
    return update_instance(season, fields)


@transaction.atomic
def set_season_archived(season: Season, archived: bool) -> Season:
    """Archive or restore a season. Its sailings keep their own archived flags."""
    return update_instance(season, {'is_archived': archived})


@transaction.atomic
def delete_season(season: Season) -> None:
    """Delete a season that nothing refers to (sailings or pricing), with its ship assignments."""
    delete_if_unused(season, owned=[SeasonShip])


# -- Rules

def _require_no_overlap(season):
    overlap = overlapping_seasons(season).first()
    if overlap:
        first, last = season.shared_days(overlap)
        error_fields = []

        if overlap.contains(season.start_date):
            error_fields += ['start_date']
        if overlap.contains(season.end_date):
            error_fields += ['end_date']

        error_fields = error_fields or ['start_date', 'end_date'] # If both are None, the season surrounds the overlap.

        raise SeasonOverlapError(
            detail=f"Season '{season.name}' overlaps with '{overlap.name}'",
            errors=[{'field': field,
                     'message': f'Overlaps from {display_date(first)} to {display_date(last)}'}
                    for field in error_fields],
        )


def _require_current_ships(ship_ids):
    """
    Check to ensure only current ships can be added to a season.

    Note: Ships already in the season may stay after being archived.
    """
    current = set(Ship.objects.filter(id__in=ship_ids, is_archived=False).values_list('id', flat=True))
    errors = [{'field': 'ship_ids', 'message': f'No current ship with id {ship_id}'}
              for ship_id in set(ship_ids) - current]
    if errors:
        raise ValidationFailedError(detail='Some ships can\'t be added to the season.', errors=errors)


def _require_no_sailings(season, ship_ids):
    """A ship that has sailings in the season stays in it, so every sailing's ship operates in its season."""
    names = list(Ship.objects.filter(Q(id__in=ship_ids), Q(sailing__season=season))
                 .distinct().order_by('name').values_list('name', flat=True))
    if names:
        raise InUseError(detail=f'These ships have sailings in the season, so they can\'t be removed from it: '
                                f'{", ".join(names)}.')


def _require_sailings_within(season, proposed):
    outside = season.sailing_set.exclude(departure_date__range=(proposed.start_date, proposed.end_date)).count()
    if outside:
        message = f'{outside} of the season\'s sailings would depart outside these dates'
        raise ValidationFailedError(detail=f'{message}. Move or delete them first.',
                                    errors=[{'field': 'start_date', 'message': message},
                                            {'field': 'end_date', 'message': message}])
