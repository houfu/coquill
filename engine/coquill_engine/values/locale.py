"""Locale data for 4.0: en-SG only (DESIGN.md §8.3). Owner: WP-A1."""

from __future__ import annotations

import datetime as dt

SUPPORTED_LOCALES = ("en-SG",)
DEFAULT_LOCALE = "en-SG"
DEFAULT_TIMEZONE = {"en-SG": "Asia/Singapore"}
#: Fallback fixed offset when zoneinfo data is missing on the host.
FALLBACK_UTC_OFFSET_HOURS = {"en-SG": 8}
#: Currency code -> (singular, plural) major-unit name.
CURRENCY_NAMES = {
    "SGD": ("Singapore dollar", "Singapore dollars"),
    "USD": ("US dollar", "US dollars"),
    "GBP": ("pound sterling", "pounds sterling"),
    "EUR": ("euro", "euros"),
    "AUD": ("Australian dollar", "Australian dollars"),
    "CAD": ("Canadian dollar", "Canadian dollars"),
    "HKD": ("Hong Kong dollar", "Hong Kong dollars"),
    "NZD": ("New Zealand dollar", "New Zealand dollars"),
    "MYR": ("Malaysian ringgit", "Malaysian ringgit"),
}
#: Currency code -> (singular, plural) minor-unit name (all have 100 per major).
CURRENCY_MINOR_NAMES = {
    "GBP": ("penny", "pence"),
    "MYR": ("sen", "sen"),
}
DEFAULT_MINOR_NAMES = ("cent", "cents")
#: Typed prefix -> code (input side). ``$`` alone is ambiguous and not listed.
CURRENCY_SYMBOLS = {
    "S$": "SGD",
    "US$": "USD",
    "A$": "AUD",
    "C$": "CAD",
    "HK$": "HKD",
    "NZ$": "NZD",
    "RM": "MYR",
    "£": "GBP",
    "€": "EUR",
}
#: Code -> printed symbol (``symbol`` money style).
CODE_SYMBOLS = {code: symbol for symbol, code in CURRENCY_SYMBOLS.items()}
#: Codes the parser accepts. Every one has two decimal places.
KNOWN_CURRENCIES = frozenset(CURRENCY_NAMES)
#: Codes a bare ``$`` may stand for.
DOLLAR_CURRENCIES = ("SGD", "USD", "AUD", "CAD", "HKD", "NZD")

MONTH_NAMES = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
WEEKDAY_NAMES = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)


def local_today(
    now_utc: dt.datetime, timezone: str | None = None, locale: str = DEFAULT_LOCALE
) -> dt.date:
    """Today's date in the pack's timezone. ``now_utc`` must be timezone-aware
    (``RunContext.now``). Uses zoneinfo; with no tz data on the host (or an
    unknown name) falls back to the locale's fixed UTC offset."""
    name = timezone or DEFAULT_TIMEZONE.get(locale, DEFAULT_TIMEZONE[DEFAULT_LOCALE])
    try:
        from zoneinfo import ZoneInfo

        return now_utc.astimezone(ZoneInfo(name)).date()
    except Exception:  # missing tz database or unknown key
        hours = FALLBACK_UTC_OFFSET_HOURS.get(locale, 8)
        return now_utc.astimezone(dt.timezone(dt.timedelta(hours=hours))).date()
