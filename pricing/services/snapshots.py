"""
What a booking stores of the price it was sold at (db.html `bookings.snapshot`: "base/custom/margins/FX/discounts").

A snapshot is one priced line for one occupancy and channel, as JSON with no numbers: decimals are strings at their
own precision, ids are UUID strings, moments are ISO 8601 with a UTC offset, and enums are their values. Amounts stay
in the price's own currency; the `fx` part records how the price was shown in the display currency. SNAPSHOT_FIELDS
lists every field and how it is read back.

These functions only work with what they are given: they read no database, clock or setting, and store nothing
(bookings write `bookings.snapshot`).
"""
import re
import uuid
from dataclasses import asdict
from datetime import datetime
from decimal import Decimal
from enum import Enum

from common.enums import (
    CustomCostAppliesTo,
    CustomCostMode,
    DiscountKind,
    FXMode,
    FXRateSource,
    Occupancy,
    PriceSource,
    SalesChannel,
)
from common.exceptions import CabinUnpricedError, ValidationFailedError


def make_snapshot(line, occupancy, channel, *, priced_at, fx_mode) -> dict:
    """The line's price for one occupancy and channel, ready to store. Raises CabinUnpricedError if it has no price."""
    pricing = line['pricing']
    if pricing is None:
        raise CabinUnpricedError()
    sale = pricing.sale(occupancy, channel)
    return encode({
        'sailing_id': line['sailing_id'],
        'cabin_id': line['cabin_id'],
        'occupancy': occupancy,
        'channel': channel,
        'source': line['source'],
        'currency': pricing.currency,
        'base_per_pax': pricing.base_per_pax,
        'single_multiplier': pricing.single_multiplier,
        'custom_costs': [_custom_cost(custom, occupancy) for custom in pricing.custom_costs],
        'cos': sale.cos,
        'margin': sale.margin,
        'rack': sale.rack,
        'discount': asdict(sale.discount) if sale.discount else None,
        'proposed': sale.proposed,
        'floor': sale.floor,
        'floor_price': sale.floor_price,
        'final': sale.final,
        'floor_applied': sale.floor_applied,
        'priced_at': priced_at,
        'fx': _fx(line, occupancy, channel, fx_mode),
    })


def read_snapshot(data) -> dict:
    """The values a snapshot was made from. Raises ValidationFailedError naming the first missing or malformed field."""
    return _read(data, SNAPSHOT_FIELDS, path='')


def encode(value):
    """Decimals as fixed-point strings (exponent kept), ids as strings, moments as ISO 8601, enums as their values."""
    if isinstance(value, dict):
        return {key: encode(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [encode(item) for item in value]
    if isinstance(value, Decimal):
        return format(value, 'f')
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if value is None or isinstance(value, (str, bool)):
        return value
    raise TypeError(f'A snapshot has no encoding for {type(value).__name__}')


# -- Readers: each takes a stored value and its path, and returns the value or raises ValidationFailedError

# What encode writes for a decimal: digits, then optionally a point and more digits. No exponent, NaN or infinity.
DECIMAL_STRING = re.compile(r'-?\d+(\.\d+)?')


def _uuid(value, path):
    """An id, as a UUID string."""
    _check(_parses(uuid.UUID, value), path, 'Must be a UUID string')
    return uuid.UUID(value)


def _enum(enum):
    """A reader for one of the enum's values."""
    def read_enum(value, path):
        _check(value in enum.values, path, f'Must be one of: {", ".join(enum.values)}')
        return enum(value)
    return read_enum


def _text(value, path):
    """A string."""
    _check(isinstance(value, str), path, 'Must be a string')
    return value


def _decimal(value, path):
    """A decimal string such as "0.1500". A JSON number is refused, since it can't keep its decimal places."""
    _check(isinstance(value, str) and DECIMAL_STRING.fullmatch(value) is not None, path, 'Must be a decimal string')
    return Decimal(value)


def _bool(value, path):
    """True or false."""
    _check(isinstance(value, bool), path, 'Must be true or false')
    return value


def _moment(value, path):
    """A moment, as an ISO 8601 timestamp with a UTC offset."""
    _check(_parses(_with_offset, value), path, 'Must be an ISO 8601 timestamp with a UTC offset')
    return _with_offset(value)


def _optional(read):
    """A reader for null or what `read` reads."""
    def read_optional(value, path):
        return None if value is None else read(value, path)
    return read_optional


def _list(fields):
    """A reader for a list of objects with these fields."""
    def read_list(value, path):
        _check(isinstance(value, list), path, 'Must be a list')
        return [_read(item, fields, f'{path}[{index}]') for index, item in enumerate(value)]
    return read_list


def _object(fields):
    """A reader for an object with these fields."""
    def read_object(value, path):
        return _read(value, fields, path)
    return read_object


# Every field of a snapshot, in order, with its reader. Amounts are in `currency` to 4 decimal places; margins, floors,
# the single multiplier, custom cost and discount values and the rate keep the precision they were stored at.
SNAPSHOT_FIELDS = {
    'sailing_id': _uuid,
    'cabin_id': _uuid,
    'occupancy': _enum(Occupancy),
    'channel': _enum(SalesChannel),
    'source': _enum(PriceSource),
    'currency': _text,
    'base_per_pax': _decimal,
    'single_multiplier': _decimal,
    'custom_costs': _list({
        'custom_cost_id': _uuid,
        'label': _text,
        'mode': _enum(CustomCostMode),
        'applies_to': _enum(CustomCostAppliesTo),
        'value': _decimal,
        'currency': _optional(_text),
        'amount': _decimal,  # what it adds for the snapshot's occupancy
    }),
    'cos': _decimal,
    'margin': _decimal,
    'rack': _decimal,
    'discount': _optional(_object({  # null when no discount applied
        'discount_id': _uuid,
        'name': _text,
        'kind': _enum(DiscountKind),
        'value': _decimal,
    })),
    'proposed': _decimal,
    'floor': _decimal,
    'floor_price': _decimal,
    'final': _decimal,
    'floor_applied': _bool,
    'priced_at': _moment,
    'fx': _object({  # every field null when the price wasn't shown in a display currency
        'mode': _optional(_enum(FXMode)),
        'display_currency': _optional(_text),
        'rate': _optional(_decimal),
        'fetched_at': _optional(_moment),  # null for a manual rate
        'manual_fallback': _optional(_bool),
        'is_stale': _optional(_bool),
        'final': _optional(_decimal),  # the final sale in the display currency
    }),
}


# -- Helpers

def _custom_cost(line, occupancy) -> dict:
    """A custom cost line with the amount it adds for the occupancy, in place of the amounts for both."""
    fields = {name: value for name, value in line.items() if name != 'amounts'}
    return {**fields, 'amount': line['amounts']['two_pax' if occupancy == Occupancy.TWO_PAX else 'single']}


def _fx(line, occupancy, channel, fx_mode) -> dict:
    """How the price was shown in the display currency (Req 8.3), with every field None when it wasn't converted."""
    rate = line['rate']
    if rate is None:
        return dict.fromkeys(['mode', 'display_currency', 'rate', 'fetched_at', 'manual_fallback', 'is_stale', 'final'])
    return {
        'mode': fx_mode,
        'display_currency': rate.quote,
        'rate': rate.rate,
        'fetched_at': rate.fetched_at,
        'manual_fallback': fx_mode == FXMode.LIVE and rate.source == FXRateSource.MANUAL,
        'is_stale': rate.is_stale,
        'final': line['shown'].sale(occupancy, channel).final,
    }


def _read(data, fields, path) -> dict:
    """Each field of `data` read by its reader, in the table's order. The first missing or bad field is raised."""
    _check(isinstance(data, dict), path or 'snapshot', 'Must be an object')
    values = {}
    for name, read in fields.items():
        field = f'{path}.{name}' if path else name
        _check(name in data, field, 'Required')
        values[name] = read(data[name], field)
    return values


def _check(ok, path, message):
    """Raise ValidationFailedError naming the field at `path` unless `ok`."""
    if not ok:
        raise ValidationFailedError(detail='The pricing snapshot can\'t be read.',
                                    errors=[{'field': path, 'message': message}])


def _parses(parse, value) -> bool:
    """Whether `value` is a string that `parse` accepts."""
    if not isinstance(value, str):
        return False
    try:
        parse(value)
    except ValueError:
        return False
    return True


def _with_offset(text) -> datetime:
    """The ISO 8601 timestamp as a datetime. Raises ValueError when it has no UTC offset."""
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        raise ValueError('No UTC offset')
    return moment
