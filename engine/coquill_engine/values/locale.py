"""Locale data for 4.0: en-SG only (DESIGN.md §8.3). Owner: WP-A1."""

from __future__ import annotations

SUPPORTED_LOCALES = ("en-SG",)
DEFAULT_LOCALE = "en-SG"
DEFAULT_TIMEZONE = {"en-SG": "Asia/Singapore"}
#: Fallback fixed offset when zoneinfo data is missing on the host.
FALLBACK_UTC_OFFSET_HOURS = {"en-SG": 8}
CURRENCY_NAMES = {
    "SGD": ("Singapore dollar", "Singapore dollars"),
    "USD": ("US dollar", "US dollars"),
    "GBP": ("pound sterling", "pounds sterling"),
    "EUR": ("euro", "euros"),
}
CURRENCY_SYMBOLS = {"S$": "SGD", "US$": "USD", "£": "GBP", "€": "EUR"}
