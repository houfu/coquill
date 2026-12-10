"""The fixed filter set (ENG-10) and mark propagation through filters
(DESIGN.md §5.2, §8.5)."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from coquill_engine.values.display import (
    MARK_END,
    MARK_START,
    PendingGate,
    TextValue,
    finalize,
    pending,
    skipped,
    wrap,
)
from coquill_engine.values.filters import (
    FILTERS,
    TYPE_FILTERS,
    f_date,
    f_in_words,
    f_iso,
    f_join,
    f_length,
    f_money,
    f_ordinal,
    f_plural,
    f_slug,
)


def w(spec_type, canonical, mark=False, fmt=None, **kw):
    return wrap(spec_type, canonical, fmt=fmt, label="Field", mark=mark, **kw)


def sgd(amount, mark=False):
    return w("money", {"amount": amount, "currency": "SGD"}, mark)


def usd(amount):
    return w("money", {"amount": amount, "currency": "USD"})


def num(text, mark=False):
    return w("number", text, mark)


def day(iso="2026-12-05", mark=False):
    return w("date", iso, mark)


# --- the set ------------------------------------------------------------------------


@pytest.mark.req("ENG-10")
def test_the_filter_set_is_exactly_the_documented_one():
    assert set(FILTERS) == {
        "date", "iso", "money", "in_words", "ordinal", "plural", "join",
        "length", "slug", "upper", "lower", "title", "capitalize", "trim",
    }  # fmt: skip
    assert TYPE_FILTERS == {
        "date": "date", "iso": "date", "money": "money", "in_words": "number",
    }  # fmt: skip
    assert all(callable(f) for f in FILTERS.values())


# --- date / iso ----------------------------------------------------------------------


@pytest.mark.req("ENG-10")
@pytest.mark.parametrize(
    "fmt,expected",
    [
        (None, "5 December 2026"),
        ("d MMMM yyyy", "5 December 2026"),
        ("dd/MM/yyyy", "05/12/2026"),
        ("d/M/yy", "5/12/26"),
        ("d MMM yyyy", "5 Dec 2026"),
        ("EEEE, d MMMM yyyy", "Saturday, 5 December 2026"),
        ("MMMM yyyy", "December 2026"),
        ("yyyy-MM-dd", "2026-12-05"),
        ("d 'day of' MMMM yyyy", "5 day of December 2026"),
        ("'Dated' d MMMM", "Dated 5 December"),
        ("d MMMM 'o''clock'", "5 December o'clock"),
        ("'EEEE' EEEE", "EEEE Saturday"),
        ("dd.MM.yyyy", "05.12.2026"),
    ],
)
def test_date_filter(fmt, expected):
    assert (f_date(day()) if fmt is None else f_date(day(), fmt)) == expected


@pytest.mark.req("ENG-10")
def test_date_filter_edge_days():
    assert f_date(day("2026-01-01"), "d MMMM yyyy") == "1 January 2026"
    assert f_date(day("2024-02-29"), "EEEE d MMMM yyyy") == "Thursday 29 February 2024"
    assert f_date(day("2026-12-31"), "dd MMM yy") == "31 Dec 26"
    assert f_date(day("2001-03-04"), "dd/MM/yy") == "04/03/01"
    assert f_date("2026-12-05") == "5 December 2026"  # raw ISO string
    assert f_date(dt.date(2026, 12, 5), "d MMM") == "5 Dec"  # raw date
    assert f_date(day(), fmt="d MMM") == "5 Dec"  # the keyword is `fmt`


@pytest.mark.req("ENG-10")
@pytest.mark.parametrize(
    "fmt", ["Q", "ddd", "MMMMM", "y", "EEE", "d 'oops", "hh:mm", "yyy"]
)
def test_date_filter_rejects_unsupported_patterns(fmt):
    with pytest.raises(ValueError):
        f_date(day(), fmt)


@pytest.mark.req("ENG-10")
@pytest.mark.parametrize("bad", ["next week", "5/12/2026", "2026-13-01", "2026-12-5x"])
def test_date_filter_rejects_non_dates(bad):
    with pytest.raises(ValueError):
        f_date(bad)


@pytest.mark.req("ENG-10")
def test_date_filter_rejects_non_date_types():
    with pytest.raises(TypeError):
        f_date(5)
    with pytest.raises(TypeError):
        f_date(dt.datetime(2026, 12, 5, 1, 2))


@pytest.mark.req("ENG-10")
def test_iso_filter():
    assert f_iso(day()) == "2026-12-05"
    assert f_iso(day("2026-01-09")) == "2026-01-09"
    assert f_iso(dt.date(2026, 1, 9)) == "2026-01-09"


# --- money ---------------------------------------------------------------------------------


@pytest.mark.req("ENG-10")
@pytest.mark.parametrize(
    "amount,style,expected",
    [
        ("48000", "code", "SGD 48,000.00"),
        ("48000", "symbol", "S$48,000.00"),
        ("48000", "plain", "48,000.00"),
        ("48000", "whole", "48,000"),
        ("48000.5", "code", "SGD 48,000.50"),
        ("0", "code", "SGD 0.00"),
        ("0", "symbol", "S$0.00"),
        ("0", "whole", "0"),
        ("0.05", "symbol", "S$0.05"),
        ("-48000", "code", "-SGD 48,000.00"),
        ("-48000", "symbol", "-S$48,000.00"),
        ("-0.5", "plain", "-0.50"),
        ("999999999999.99", "plain", "999,999,999,999.99"),
        ("1234567", "whole", "1,234,567"),
        ("100", "code", "SGD 100.00"),
        ("1000", "plain", "1,000.00"),
        ("999.995", "plain", "1,000.00"),  # computed values round half up
        ("0.005", "plain", "0.01"),
        ("2.675", "plain", "2.68"),
        ("-0.004", "plain", "0.00"),  # never a negative zero
    ],
)
def test_money_filter(amount, style, expected):
    assert f_money(sgd(amount), style) == expected


@pytest.mark.req("ENG-10")
def test_money_filter_default_is_code_and_currencies_have_symbols():
    assert f_money(sgd("5")) == "SGD 5.00"
    assert f_money(usd("5"), "symbol") == "US$5.00"
    assert f_money(w("money", {"amount": "5", "currency": "GBP"}), "symbol") == "£5.00"
    assert f_money(w("money", {"amount": "5", "currency": "EUR"}), "symbol") == "€5.00"
    assert f_money({"amount": "5", "currency": "JPY"}, "symbol") == "JPY 5.00"
    assert f_money((Decimal("7.5"), "SGD")) == "SGD 7.50"


@pytest.mark.req("ENG-10")
def test_money_whole_refuses_cents_instead_of_rounding_silently():
    with pytest.raises(ValueError):
        f_money(sgd("48000.50"), "whole")
    assert f_money(sgd("48000.004"), "whole") == "48,000"  # rounds to .00 first


@pytest.mark.req("ENG-10")
def test_money_filter_errors():
    with pytest.raises(ValueError):
        f_money(sgd("1"), "euros")
    with pytest.raises(ValueError):
        f_money(num("5"), "code")  # no currency to print
    assert f_money(num("5000"), "plain") == "5,000.00"  # a bare number can be plain
    with pytest.raises(TypeError):
        f_money(None)


# --- amount in words -----------------------------------------------------------------------------


@pytest.mark.req("ENG-10")
@pytest.mark.parametrize(
    "value,expected",
    [
        ("0", "zero"),
        ("1", "one"),
        ("7", "seven"),
        ("10", "ten"),
        ("11", "eleven"),
        ("13", "thirteen"),
        ("19", "nineteen"),
        ("20", "twenty"),
        ("21", "twenty-one"),
        ("48", "forty-eight"),
        ("99", "ninety-nine"),
        ("100", "one hundred"),
        ("101", "one hundred and one"),
        ("110", "one hundred and ten"),
        ("999", "nine hundred and ninety-nine"),
        ("1000", "one thousand"),
        ("1001", "one thousand and one"),
        ("1010", "one thousand and ten"),
        ("1100", "one thousand one hundred"),
        ("1101", "one thousand one hundred and one"),
        ("48000", "forty-eight thousand"),
        ("48001", "forty-eight thousand and one"),
        ("100000", "one hundred thousand"),
        ("100001", "one hundred thousand and one"),
        ("123456", "one hundred and twenty-three thousand four hundred and fifty-six"),
        ("1000000", "one million"),
        ("1000001", "one million and one"),
        ("1000100", "one million one hundred"),
        ("1050000", "one million fifty thousand"),
        ("2500000", "two million five hundred thousand"),
        ("1000000000", "one billion"),
        ("1000000000000", "one trillion"),
        ("999999999999999", "nine hundred and ninety-nine trillion nine hundred and ninety-nine billion nine hundred and ninety-nine million nine hundred and ninety-nine thousand nine hundred and ninety-nine"),
        ("1000000000000000000", "one quintillion"),
        ("-5", "minus five"),
        ("-48000", "minus forty-eight thousand"),
        ("12.5", "twelve point five"),
        ("12.05", "twelve point zero five"),
        ("0.5", "zero point five"),
        ("-0.25", "minus zero point two five"),
        ("3.14159", "three point one four one five nine"),
    ],
)  # fmt: skip
def test_in_words_plain(value, expected):
    assert f_in_words(num(value)) == expected


@pytest.mark.req("ENG-10")
def test_in_words_accepts_money_and_raw_numbers_and_names_the_limit():
    assert f_in_words(sgd("48000")) == "forty-eight thousand"
    assert f_in_words(48000) == "forty-eight thousand"
    assert f_in_words(Decimal("21")) == "twenty-one"
    assert f_in_words(10**33) == "one decillion"
    assert f_in_words(10**35) == "one hundred decillion"
    with pytest.raises(ValueError):
        f_in_words(10**36)
    with pytest.raises(ValueError):
        f_in_words(num("1"), "shout")


@pytest.mark.req("ENG-10")
@pytest.mark.parametrize(
    "amount,cur,expected",
    [
        ("48000", "SGD", "forty-eight thousand Singapore dollars"),
        ("1", "SGD", "one Singapore dollar"),
        ("0", "SGD", "zero Singapore dollars"),
        ("2", "SGD", "two Singapore dollars"),
        ("48000.50", "SGD", "forty-eight thousand Singapore dollars and fifty cents"),
        ("1.01", "SGD", "one Singapore dollar and one cent"),
        ("0.99", "SGD", "zero Singapore dollars and ninety-nine cents"),
        ("0.01", "SGD", "zero Singapore dollars and one cent"),
        ("100.05", "USD", "one hundred US dollars and five cents"),
        ("1", "USD", "one US dollar"),
        ("1.01", "GBP", "one pound sterling and one penny"),
        ("5.02", "GBP", "five pounds sterling and two pence"),
        ("3", "EUR", "three euros"),
        ("3.5", "MYR", "three Malaysian ringgit and fifty sen"),
        ("-12.5", "SGD", "minus twelve Singapore dollars and fifty cents"),
        ("1000000", "SGD", "one million Singapore dollars"),
        ("1234567.89", "SGD", "one million two hundred and thirty-four thousand five hundred and sixty-seven Singapore dollars and eighty-nine cents"),
        ("0.999", "SGD", "one Singapore dollar"),  # rounds half up to 1.00
        ("999999999999999999.99", "SGD", "nine hundred and ninety-nine quadrillion nine hundred and ninety-nine trillion nine hundred and ninety-nine billion nine hundred and ninety-nine million nine hundred and ninety-nine thousand nine hundred and ninety-nine Singapore dollars and ninety-nine cents"),
    ],
)  # fmt: skip
def test_in_words_money_style(amount, cur, expected):
    value = w("money", {"amount": amount, "currency": cur})
    assert f_in_words(value, "money") == expected


@pytest.mark.req("ENG-10")
def test_in_words_money_style_needs_a_money_value():
    with pytest.raises(ValueError):
        f_in_words(num("5"), "money")
    assert f_in_words({"amount": "2", "currency": "XYZ"}, "money") == "two XYZ"


# --- ordinal ----------------------------------------------------------------------------------------


@pytest.mark.req("ENG-10")
@pytest.mark.parametrize(
    "n,expected",
    [
        (0, "0th"), (1, "1st"), (2, "2nd"), (3, "3rd"), (4, "4th"), (5, "5th"),
        (9, "9th"), (10, "10th"), (11, "11th"), (12, "12th"), (13, "13th"),
        (14, "14th"), (20, "20th"), (21, "21st"), (22, "22nd"), (23, "23rd"),
        (24, "24th"), (31, "31st"), (100, "100th"), (101, "101st"), (102, "102nd"),
        (103, "103rd"), (104, "104th"), (110, "110th"), (111, "111th"), (112, "112th"),
        (113, "113th"), (114, "114th"), (121, "121st"), (211, "211th"), (212, "212th"),
        (213, "213th"), (1011, "1011th"), (1012, "1012th"), (1013, "1013th"),
        (1021, "1021st"), (10001, "10001st"),
    ],
)  # fmt: skip
def test_ordinal_suffix(n, expected):
    assert f_ordinal(n) == expected
    assert f_ordinal(num(str(n)), "suffix") == expected


@pytest.mark.req("ENG-10")
@pytest.mark.parametrize(
    "n,expected",
    [
        (0, "zeroth"), (1, "first"), (2, "second"), (3, "third"), (4, "fourth"),
        (5, "fifth"), (6, "sixth"), (8, "eighth"), (9, "ninth"), (11, "eleventh"),
        (12, "twelfth"), (13, "thirteenth"), (19, "nineteenth"), (20, "twentieth"),
        (21, "twenty-first"), (22, "twenty-second"), (30, "thirtieth"),
        (40, "fortieth"), (99, "ninety-ninth"), (100, "one hundredth"),
        (101, "one hundred and first"), (111, "one hundred and eleventh"),
        (112, "one hundred and twelfth"), (113, "one hundred and thirteenth"),
        (1000, "one thousandth"), (1001, "one thousand and first"),
        (1000000, "one millionth"),
    ],
)  # fmt: skip
def test_ordinal_words(n, expected):
    assert f_ordinal(n, "words") == expected


@pytest.mark.req("ENG-10")
@pytest.mark.parametrize("bad", [-1, 1.5, Decimal("2.5")])
def test_ordinal_rejects_negatives_and_fractions(bad):
    with pytest.raises(ValueError):
        f_ordinal(bad)


@pytest.mark.req("ENG-10")
def test_ordinal_style_and_integral_decimals():
    with pytest.raises(ValueError):
        f_ordinal(1, "roman")
    assert f_ordinal(Decimal("3.0")) == "3rd"  # an integral decimal is fine


# --- plural ---------------------------------------------------------------------------------------------


@pytest.mark.req("ENG-10")
@pytest.mark.parametrize(
    "count,expected",
    [
        (1, "day"), (0, "days"), (2, "days"), (11, "days"), (100, "days"),
        (1.0, "day"), (Decimal("1.00"), "day"), (1.5, "days"), (0.5, "days"),
        (-1, "day"), (-2, "days"),
    ],
)  # fmt: skip
def test_plural_with_numbers(count, expected):
    assert f_plural(count, "day", "days") == expected


@pytest.mark.req("ENG-10")
def test_plural_with_wrappers_and_lists():
    assert f_plural(num("1"), "party", "parties") == "party"
    assert f_plural(num("3"), "party", "parties") == "parties"
    assert f_plural(["a"], "party", "parties") == "party"
    assert f_plural(["a", "b"], "party", "parties") == "parties"
    assert f_plural([], "party", "parties") == "parties"
    assert f_plural(({"x": 1},), "party", "parties") == "party"


# --- join -------------------------------------------------------------------------------------------------


@pytest.mark.req("ENG-10")
def test_join():
    assert f_join(["A", "B", "C"]) == "A, B, C"
    assert f_join(["A", "B", "C"], "; ") == "A; B; C"
    assert f_join(["A", "B", "C"], ", ", " and ") == "A, B and C"
    assert f_join(["A", "B"], ", ", " and ") == "A and B"
    assert f_join(["A"], ", ", " and ") == "A"
    assert f_join([], ", ", " and ") == ""
    assert f_join(["A", "B", "C"], last=" or ") == "A, B or C"
    assert f_join([TextValue("A"), day(), sgd("5"), num("1000")]) == (
        "A, 5 December 2026, SGD 5.00, 1,000"
    )
    assert f_join(skipped()) == ""


@pytest.mark.req("ENG-10")
def test_join_by_attribute_and_skipped_items():
    items = [{"name": TextValue("A")}, {"name": skipped()}, {"name": TextValue("C")}]
    assert f_join(items, ", ", " and ", "name") == "A and C"
    with pytest.raises(KeyError):
        f_join(items, attribute="nope")


@pytest.mark.req("ENG-10")
@pytest.mark.parametrize("bad", ["Acme", TextValue("Acme"), 5, None, day()])
def test_join_refuses_a_non_list(bad):
    with pytest.raises(TypeError):
        f_join(bad)


@pytest.mark.req("ENG-10")
def test_join_refuses_none_items():
    with pytest.raises(TypeError):
        f_join(["A", None])


# --- length --------------------------------------------------------------------------------------------------


@pytest.mark.req("ENG-10")
def test_length():
    assert f_length(["a", "b"]) == 2 and f_length([]) == 0 and f_length({"a": 1}) == 1
    assert f_length("Acme") == 4 and f_length(TextValue("Acme")) == 4
    assert f_length(TextValue("Acme", True)) == 4
    assert f_length(day()) == len("5 December 2026")
    assert f_length(skipped()) == 0
    assert f_length(TextValue("é" * 11_000)) == 11_000
    with pytest.raises(PendingGate):
        f_length(pending("x"))
    with pytest.raises(TypeError):
        f_length(None)


# --- slug -----------------------------------------------------------------------------------------------------


@pytest.mark.req("ENG-10")
@pytest.mark.parametrize(
    "text,expected",
    [
        ("Baker & Finch Energy LLP", "baker-finch-energy-llp"),
        ("  Acme   Pte. Ltd.  ", "acme-pte-ltd"),
        ("Müller & Söhne", "muller-sohne"),
        ("Straße", "strasse"),
        ("Zoë's Café", "zoe-s-cafe"),
        ("Łódź Ørsted Đ", "lodz-orsted-d"),
        ("___", ""),
        ("日本語", ""),
        ("A--B__C", "a-b-c"),
        ("2026-12-05", "2026-12-05"),
        ("x" * 100, "x" * 60),
        ("ａｂｃ", "abc"),  # full-width letters fold to ASCII
    ],
)
def test_slug(text, expected):
    assert f_slug(text) == expected
    assert len(f_slug(text)) <= 60
    assert not f_slug(text).endswith("-")


@pytest.mark.req("ENG-10")
def test_slug_never_ends_with_a_dash_after_truncation():
    out = f_slug("a" * 59 + " b")
    assert out == "a" * 59 and not out.endswith("-")
    assert len(f_slug(" ".join(["ab"] * 40))) <= 60


# --- text filters -----------------------------------------------------------------------------------------------


@pytest.mark.req("ENG-10")
def test_text_filters():
    up, low, title, cap, trim = (
        FILTERS[n] for n in ("upper", "lower", "title", "capitalize", "trim")
    )
    assert up("acme Ltd") == "ACME LTD" and low("ACME Ltd") == "acme ltd"
    assert title("o'brien don't mcdonald-smith (pte) ltd") == (
        "O'brien Don't Mcdonald-Smith (Pte) Ltd"
    )
    assert cap("hELLO wORLD") == "Hello world"
    assert trim("  x \n") == "x"
    assert up(day()) == "5 DECEMBER 2026"
    assert low(w("choice", "SIAC")) == "siac"
    assert up(TextValue("é")) == "É"
    assert not isinstance(up(TextValue("a")), TextValue)
    for name in ("upper", "lower", "title", "capitalize", "trim", "slug"):
        with pytest.raises(TypeError):
            FILTERS[name](None)


# --- placeholders through filters -------------------------------------------------------------------------------


@pytest.mark.req("ENG-10", "ENG-6")
def test_skipped_prints_nothing_through_every_printing_filter():
    s = skipped()
    for name in (
        "date", "iso", "money", "in_words", "ordinal", "slug",
        "upper", "lower", "title", "capitalize", "trim",
    ):  # fmt: skip
        assert FILTERS[name](s) == ""
    assert f_plural(s, "a", "b") == ""


@pytest.mark.req("ENG-10", "ENG-6")
def test_pending_prints_its_placeholder_through_printing_filters():
    p = pending("Closing date")
    assert f_date(p, "d MMM") == "[PENDING: Closing date]"
    assert f_money(p) == "[PENDING: Closing date]"
    assert FILTERS["upper"](p) == "[PENDING: Closing date]"
    marked = f_date(pending("X", mark=True))
    assert isinstance(marked, TextValue) and marked.mark


# --- the review-copy mark through filters ---------------------------------------------------------------------------


MARKED_CALLS = [
    ("date", lambda m: f_date(day(mark=m), "d MMM yyyy")),
    ("iso", lambda m: f_iso(day(mark=m))),
    ("money", lambda m: f_money(sgd("5", m), "symbol")),
    ("in_words", lambda m: f_in_words(num("21", m))),
    ("in_words_money", lambda m: f_in_words(sgd("21", m), "money")),
    ("ordinal", lambda m: f_ordinal(num("3", m))),
    ("ordinal_words", lambda m: f_ordinal(num("3", m), "words")),
    ("plural", lambda m: f_plural(num("3", m), "day", "days")),
    ("slug", lambda m: f_slug(TextValue("Acme Ltd", m))),
    ("upper", lambda m: FILTERS["upper"](TextValue("acme", m))),
    ("lower", lambda m: FILTERS["lower"](TextValue("ACME", m))),
    ("title", lambda m: FILTERS["title"](TextValue("acme ltd", m))),
    ("capitalize", lambda m: FILTERS["capitalize"](TextValue("acme", m))),
    ("trim", lambda m: FILTERS["trim"](TextValue(" acme ", m))),
    ("join", lambda m: f_join([TextValue("A"), TextValue("B", m)], ", ", " and ")),
]


@pytest.mark.req("GEN-13", "ENG-10")
@pytest.mark.parametrize("name,call", MARKED_CALLS)
def test_filter_returns_marked_text_when_the_input_was_marked(name, call):
    plain, marked = call(False), call(True)
    assert not (isinstance(plain, TextValue) and plain.mark)
    assert isinstance(marked, TextValue) and marked.mark
    assert str.__str__(marked) == str.__str__(plain)  # same text, only the mark differs
    assert marked == plain and len(marked) == len(plain)
    assert finalize(marked) == MARK_START + finalize(plain) + MARK_END


@pytest.mark.req("GEN-13", "ENG-10")
def test_chained_filters_keep_the_mark():
    step = FILTERS["upper"](FILTERS["trim"](TextValue("  acme ", True)))
    assert finalize(step) == MARK_START + "ACME" + MARK_END
    assert finalize(f_date(day(mark=True), "d MMM")) == MARK_START + "5 Dec" + MARK_END


@pytest.mark.req("GEN-13", "ENG-10")
def test_length_is_the_same_with_and_without_the_mark():
    assert f_length(TextValue("Acme", True)) == f_length(TextValue("Acme", False)) == 4
    assert f_length(day(mark=True)) == f_length(day())
    assert f_length([TextValue("a", True)]) == 1
    assert isinstance(f_length(TextValue("x", True)), int)


@pytest.mark.req("GEN-13", "ENG-10")
def test_filters_tests_and_truthiness_are_mark_blind():
    for m in (False, True):
        assert (f_length(TextValue("Acme", m)) > 3) is True
        assert bool(TextValue("Acme", m)) is True
        assert f_plural(num("1", m), "day", "days") == "day"
