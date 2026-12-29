"""
The rate lookup for display currencies (spec2 §5, D8): `rates_to` finds the rate from each price currency to the
display currency (live direct, live inverse, manual direct, manual inverse), and `fx_info` reports how a response
was converted.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from catalogs.models import ExchangeRatesManual, FXRatesCache
from catalogs.services.fx import Rate, fx_info, rates_to
from common.enums import FXMode, FXRateSource
from common.exceptions import FXRateMissingError

pytestmark = pytest.mark.django_db

MOMENT = datetime(2025, 8, 1, 12, tzinfo=timezone.utc)  # the moment the request is priced
MANUAL, LIVE = FXRateSource.MANUAL, FXRateSource.LIVE


def manual(base, quote, rate):
    ExchangeRatesManual.objects.create(base=base, quote=quote, rate=Decimal(rate))


def live(base, quote, rate, *, age=timedelta(hours=1), provider='xe'):
    return FXRatesCache.objects.create(provider=provider, base=base, quote=quote, rate=Decimal(rate),
                                       fetched_at=MOMENT - age)


def rate(currency='EUR', display='USD', fx_mode=FXMode.MANUAL) -> Rate:
    return rates_to(display, {currency}, fx_mode=fx_mode, moment=MOMENT)[currency]


def test_manual_mode_uses_the_manual_rate_even_when_a_live_one_exists():
    manual('EUR', 'USD', '1.08')
    live('EUR', 'USD', '1.20')
    assert rate() == Rate('EUR', 'USD', Decimal('1.08000000'), MANUAL)


def test_manual_inverse_rate_is_one_over_the_rate_rounded_half_up_to_8_places():
    manual('USD', 'EUR', '1.5')
    assert rate() == Rate('EUR', 'USD', Decimal('0.66666667'), MANUAL, inverse=True)


def test_live_mode_tries_live_direct_then_live_inverse_then_manual():
    manual('EUR', 'USD', '1.10')
    inverse = live('USD', 'EUR', '0.8')
    direct = live('EUR', 'USD', '1.20')
    assert rate(fx_mode=FXMode.LIVE) == Rate('EUR', 'USD', Decimal('1.20000000'), LIVE,
                                             fetched_at=direct.fetched_at)
    direct.delete()
    assert rate(fx_mode=FXMode.LIVE) == Rate('EUR', 'USD', Decimal('1.25000000'), LIVE, inverse=True,
                                             fetched_at=inverse.fetched_at)
    inverse.delete()
    assert rate(fx_mode=FXMode.LIVE) == Rate('EUR', 'USD', Decimal('1.10000000'), MANUAL)


def test_live_mode_reports_the_manual_fallback():
    manual('EUR', 'USD', '1.10')
    info = fx_info(FXMode.LIVE, 'USD', [rate(fx_mode=FXMode.LIVE)])
    assert info['rates'][0]['manual_fallback'] is True
    assert (info['rates_fetched_at'], info['is_stale']) == (None, False)


def test_the_latest_fetched_at_of_any_provider_wins():
    live('EUR', 'USD', '1.09', age=timedelta(hours=1), provider='ecb')
    live('EUR', 'USD', '1.08', age=timedelta(hours=2), provider='xe')
    assert rate(fx_mode=FXMode.LIVE).rate == Decimal('1.09')


@pytest.mark.parametrize('hours', [12, 3])
@pytest.mark.parametrize('extra, stale', [(timedelta(0), False), (timedelta(seconds=1), True)])
def test_a_live_rate_is_stale_only_when_strictly_older_than_the_setting(settings, hours, extra, stale):
    settings.FX_STALE_AFTER_HOURS = hours
    live('EUR', 'USD', '1.08', age=timedelta(hours=hours) + extra)
    found = rate(fx_mode=FXMode.LIVE)
    assert found.is_stale is stale
    assert fx_info(FXMode.LIVE, 'USD', [found])['is_stale'] is stale


def test_fx_info_lists_rates_by_currency_with_the_oldest_live_fetched_at():
    older = live('GBP', 'USD', '1.27', age=timedelta(hours=5))
    live('EUR', 'USD', '1.08', age=timedelta(hours=1))
    rates = rates_to('USD', {'GBP', 'EUR', 'USD'}, fx_mode=FXMode.LIVE, moment=MOMENT)
    info = fx_info(FXMode.LIVE, 'USD', rates.values())
    assert [r['base'] for r in info['rates']] == ['EUR', 'GBP', 'USD']
    assert info['rates_fetched_at'] == older.fetched_at


def test_every_missing_pair_is_named():
    manual('CHF', 'USD', '1.13')
    with pytest.raises(FXRateMissingError) as error:
        rates_to('USD', {'GBP', 'CHF', 'EUR'}, fx_mode=FXMode.LIVE, moment=MOMENT)
    assert error.value.type == 'FX_RATE_MISSING'
    assert error.value.errors == [{'field': 'display_currency', 'message': 'No EUR→USD rate'},
                                  {'field': 'display_currency', 'message': 'No GBP→USD rate'}]


def test_the_same_currency_has_a_rate_of_one_without_reading_any_table(django_assert_num_queries):
    with django_assert_num_queries(0):
        rates = rates_to('EUR', {'EUR'}, fx_mode=FXMode.LIVE, moment=MOMENT)
    assert rates == {'EUR': Rate('EUR', 'EUR', Decimal('1.00000000'), FXRateSource.SAME_CURRENCY)}


def test_fx_info_without_a_display_currency():
    assert fx_info(FXMode.MANUAL, None, []) == {
        'mode': FXMode.MANUAL, 'display_currency': None, 'rates': [], 'rates_fetched_at': None, 'is_stale': False,
    }
