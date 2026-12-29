from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Dict, Optional

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from catalogs.models import ExchangeRatesManual, FXRatesCache
from common.enums import FXMode, FXRateSource
from common.exceptions import FXRateMissingError


@transaction.atomic
def update_manual_rates(rates: list[dict]) -> list[ExchangeRatesManual]:
    """Insert each base/quote pair, or update its rate if the pair already exists."""
    now = timezone.now()
    return ExchangeRatesManual.objects.bulk_create(
        [ExchangeRatesManual(base=r['base'], quote=r['quote'], rate=r['rate'], updated_at=now) for r in rates],
        update_conflicts=True, unique_fields=['base', 'quote'], update_fields=['rate', 'updated_at'],
    )


# -- Rate lookup (D8): the rate from each price currency to a display currency. Reads the rate tables, never writes.

EIGHT_PLACES = Decimal('0.00000001')


@dataclass(frozen=True)
class Rate:
    """The rate used to show `base` amounts in `quote`, and where it came from (spec2 §5, D8)."""
    base: str
    quote: str
    rate: Decimal                          # 8 decimal places
    source: FXRateSource                   # same-currency, manual or live
    inverse: bool = False                  # calculated as 1 ÷ the quote→base rate
    fetched_at: Optional[datetime] = None  # live rates only
    is_stale: bool = False


def rates_to(display_currency, currencies, *, fx_mode, moment) -> Dict[str, Rate]:
    """
    The rate from each currency to the display currency, looked up once per pair (D8): a live rate (in live mode),
    then the manual rate, each direct or else 1 ÷ the inverse. Raises FXRateMissingError naming every pair without one.
    """
    others = set(currencies) - {display_currency}
    manual = _latest(ExchangeRatesManual.objects, others, display_currency) if others else {}
    live = (_latest(FXRatesCache.objects.order_by('fetched_at'), others, display_currency)
            if others and fx_mode == FXMode.LIVE else {})

    rates = {currency: _rate(currency, display_currency, live, manual, moment) for currency in others}
    _require_rates(rates, display_currency)
    if display_currency in currencies:
        rates[display_currency] = Rate(display_currency, display_currency, Decimal('1.00000000'),
                                       FXRateSource.SAME_CURRENCY)
    return rates


def fx_info(fx_mode, display_currency, rates) -> dict:
    """
    How a response's amounts were converted: the mode, the display currency, each rate used, when the oldest live
    rate was fetched, and whether any live rate is stale (fields.html G4).
    """
    rates = sorted(rates, key=lambda rate: rate.base)
    fetched = [rate.fetched_at for rate in rates if rate.source == FXRateSource.LIVE]
    return {
        'mode': fx_mode,
        'display_currency': display_currency,
        'rates': [{**asdict(rate), 'manual_fallback': fx_mode == FXMode.LIVE and rate.source == FXRateSource.MANUAL}
                  for rate in rates],
        'rates_fetched_at': min(fetched, default=None),
        'is_stale': any(rate.is_stale for rate in rates),
    }


def _latest(rows, currencies, display_currency) -> dict:
    """The rows for both directions of each currency's pair with the display currency, by (base, quote): one query."""
    pairs = Q(base__in=currencies, quote=display_currency) | Q(base=display_currency, quote__in=currencies)
    # Each row replaces the one before it for the same pair. The cache is read oldest first, so when several providers
    # have a rate for a pair, the one fetched last wins (D8).
    return {(row.base, row.quote): row for row in rows.filter(pairs)}


def _rate(currency, display_currency, live, manual, moment) -> Optional[Rate]:
    """The first rate found: live direct, live inverse, manual direct, manual inverse (Req 7.5), or None."""
    for source, rows in ((FXRateSource.LIVE, live), (FXRateSource.MANUAL, manual)):
        for inverse in (False, True):
            row = rows.get((display_currency, currency) if inverse else (currency, display_currency))
            if row:
                return _from_row(row, source, inverse, moment)
    return None


def _from_row(row, source, inverse, moment) -> Rate:
    """A rate table row as a Rate, turned around (1 ÷ its rate, half up to 8 places) when it's the inverse pair."""
    base, quote = (row.quote, row.base) if inverse else (row.base, row.quote)
    rate = (1 / row.rate if inverse else row.rate).quantize(EIGHT_PLACES, ROUND_HALF_UP)
    if source == FXRateSource.MANUAL:
        return Rate(base, quote, rate, source, inverse)
    return Rate(base, quote, rate, source, inverse, fetched_at=row.fetched_at, is_stale=_is_stale(row, moment))


def _is_stale(row, moment) -> bool:
    """Fetched more than FX_STALE_AFTER_HOURS before the moment priced; exactly that old isn't stale (Req 7.11)."""
    return row.fetched_at < moment - timedelta(hours=settings.FX_STALE_AFTER_HOURS)


def _require_rates(rates, display_currency):
    """Raise FXRateMissingError with one error per currency that has no rate to the display currency (Req 7.7)."""
    missing = sorted(currency for currency, rate in rates.items() if rate is None)
    if missing:
        raise FXRateMissingError(errors=[
            {'field': 'display_currency', 'message': f'No {currency}→{display_currency} rate'} for currency in missing])
