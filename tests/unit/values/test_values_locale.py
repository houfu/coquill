"""en-SG locale data, timezone fallback and the type table (DESIGN.md §8.1, §8.3)."""

from __future__ import annotations

import datetime as dt

import pytest

from coquill_engine.schema.common import FieldType
from coquill_engine.values import locale as loc
from coquill_engine.values.types import (
    BOOLEAN_PREFIXES,
    MAX_VALUE_CHARS,
    SHORT,
    SUFFIX_TYPES,
)


@pytest.mark.req("ENG-6")
def test_only_en_sg_is_supported():
    assert loc.SUPPORTED_LOCALES == ("en-SG",)
    assert loc.DEFAULT_LOCALE == "en-SG"
    assert loc.DEFAULT_TIMEZONE["en-SG"] == "Asia/Singapore"


@pytest.mark.req("ENG-6")
def test_today_is_the_date_in_the_pack_timezone():
    late_utc = dt.datetime(2026, 12, 4, 20, 30, tzinfo=dt.timezone.utc)
    assert loc.local_today(late_utc) == dt.date(2026, 12, 5)  # 04:30 in Singapore
    try:
        from zoneinfo import ZoneInfo

        ZoneInfo("America/New_York")
    except Exception:
        pytest.skip("no tz database on this host (the fallback test covers it)")
    assert loc.local_today(late_utc, "UTC") == dt.date(2026, 12, 4)
    assert loc.local_today(late_utc, "America/New_York") == dt.date(2026, 12, 4)


@pytest.mark.req("ENG-6")
def test_today_falls_back_to_fixed_utc_plus_8_without_tz_data():
    late_utc = dt.datetime(2026, 12, 4, 20, 30, tzinfo=dt.timezone.utc)
    assert loc.local_today(late_utc, "Not/AZone") == dt.date(2026, 12, 5)
    early = dt.datetime(2026, 12, 4, 15, 59, tzinfo=dt.timezone.utc)
    assert loc.local_today(early, "Not/AZone") == dt.date(2026, 12, 4)


@pytest.mark.req("ENG-6")
def test_every_known_currency_has_names_and_a_symbol_round_trip():
    for code in loc.KNOWN_CURRENCIES:
        assert code in loc.CURRENCY_NAMES
    for symbol, code in loc.CURRENCY_SYMBOLS.items():
        assert loc.CODE_SYMBOLS[code] == symbol
    assert "$" not in loc.CURRENCY_SYMBOLS  # a bare dollar sign is ambiguous


@pytest.mark.req("ENG-6")
def test_type_table_covers_every_field_type():
    assert set(SHORT) == set(FieldType)
    assert MAX_VALUE_CHARS == 200_000
    assert ("_date", FieldType.DATE) in SUFFIX_TYPES
    assert "is_" in BOOLEAN_PREFIXES
