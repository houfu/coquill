"""Locale-aware parsing (ENG-6) and the text-never-coerces rule (D6)."""

from __future__ import annotations

import datetime as dt

import pytest

from coquill_engine.schema.common import FieldType as T
from coquill_engine.schema.compiled import ChoiceSpec
from coquill_engine.values.parse import parse_value, resolve_default

from values_testkit import TODAY, make_spec


def parse(ftype, text, today=TODAY, **spec_kwargs):
    return parse_value(make_spec(ftype, **spec_kwargs), text, today=today)


def money(amount, currency="SGD"):
    return {"amount": amount, "currency": currency}


# --- dates ---------------------------------------------------------------------


@pytest.mark.req("ENG-6")
def test_acceptance_5_12_under_en_sg_is_5_december_and_flagged():
    r = parse(T.DATE, "5/12")
    assert r.status == "confirm"
    assert r.value == "2026-12-05"
    assert r.display == "5 December 2026"
    assert "day/month" in r.reason
    assert "year assumed" in r.reason


@pytest.mark.req("ENG-6")
@pytest.mark.parametrize(
    "text,value",
    [
        ("2026-12-05", "2026-12-05"),
        ("2026/12/05", "2026-12-05"),
        ("2026.12.5", "2026-12-05"),
        ("5 December 2026", "2026-12-05"),
        ("5 Dec 2026", "2026-12-05"),
        ("5 dec 2026", "2026-12-05"),
        ("5th December 2026", "2026-12-05"),
        ("December 5, 2026", "2026-12-05"),
        ("Dec 5 2026", "2026-12-05"),
        ("Sept 3, 2026", "2026-09-03"),
        ("25/12/2026", "2026-12-25"),
        ("13/5/2026", "2026-05-13"),
        ("5/5/2026", "2026-05-05"),  # both parts equal: no ambiguity
        ("29/2/2024", "2024-02-29"),
    ],
)
def test_unambiguous_dates_are_ok(text, value):
    r = parse(T.DATE, text)
    assert (r.status, r.value, r.reason) == ("ok", value, None)


@pytest.mark.req("ENG-6")
@pytest.mark.parametrize(
    "text,value",
    [
        ("5/12/2026", "2026-12-05"),
        ("05.12.2026", "2026-12-05"),
        ("5-12-2026", "2026-12-05"),
        ("12/5/2026", "2026-05-12"),  # day/month, never US month/day
        ("1/2/2026", "2026-02-01"),
    ],
)
def test_ambiguous_numeric_dates_are_confirm_in_day_month_order(text, value):
    r = parse(T.DATE, text)
    assert r.status == "confirm"
    assert r.value == value
    assert "day/month" in r.reason
    assert "year assumed" not in r.reason


@pytest.mark.req("ENG-6")
@pytest.mark.parametrize(
    "text,value,says",
    [
        ("5/12", "2026-12-05", "day/month"),
        ("12/5", "2026-05-12", "day/month"),
        ("13/5", "2026-05-13", None),  # unambiguous day, but no year
        ("25/12", "2026-12-25", None),
        ("5 Dec", "2026-12-05", None),
        ("Dec 5", "2026-12-05", None),
        ("5th Dec", "2026-12-05", None),
    ],
)
def test_year_less_dates_assume_the_current_year_and_are_confirm(text, value, says):
    r = parse(T.DATE, text)
    assert (r.status, r.value) == ("confirm", value)
    assert "year assumed (2026)" in r.reason
    if says:
        assert says in r.reason


@pytest.mark.req("ENG-6")
def test_year_assumed_uses_the_given_today_not_the_clock():
    r = parse(T.DATE, "5/12", today=dt.date(2031, 1, 2))
    assert r.value == "2031-12-05"


@pytest.mark.req("ENG-6")
@pytest.mark.parametrize(
    "text,value",
    [
        ("5/12/26", "2026-12-05"),
        ("13/5/99", "1999-05-13"),
        ("1/1/75", "2075-01-01"),  # window: 50 years back to 49 ahead of 2026
        ("1/1/76", "1976-01-01"),
        ("5 Dec 26", "2026-12-05"),
        ("5.12.00", "2000-12-05"),
    ],
)
def test_two_digit_years_use_a_window_and_are_always_confirm(text, value):
    r = parse(T.DATE, text)
    assert r.status == "confirm"
    assert r.value == value
    assert "two-digit year" in r.reason


@pytest.mark.req("ENG-6")
@pytest.mark.parametrize(
    "text",
    [
        "5/13",  # month 13: not day/month, and not guessed as month/day
        "5/13/2026",
        "31/4/2026",  # April has 30 days
        "29/2/2025",
        "29/2",  # 2026 is not a leap year
        "0/1/2026",
        "32/1/2026",
        "5/12/0026",  # year before 1000
        "5/12/202",  # three-digit year
        "2026-13-01",
        "2026-02-30",
        "5/12-2026",  # mixed separators
        "Dec 2026",  # month and year, no day
        "5 Decembre 2026",
        "",
        "   ",
    ],
)
def test_impossible_or_unreadable_dates_are_rejected(text):
    r = parse(T.DATE, text)
    assert r.status == "rejected"
    assert r.value is None
    assert r.reason


@pytest.mark.req("ENG-6")
@pytest.mark.parametrize(
    "text",
    ["next Friday", "tomorrow", "end of month", "Yesterday", "in 2 weeks", "next week"],
)
def test_relative_dates_are_rejected_with_the_documented_hint(text):
    r = parse(T.DATE, text)
    assert r.status == "rejected"
    assert "relative date: give the date" in r.reason
    assert "!from suggested" in r.reason


@pytest.mark.req("ENG-6")
def test_today_resolves_and_the_echo_shows_the_concrete_date():
    for word in ("today", "Today", " TODAY "):
        r = parse(T.DATE, word)
        assert (r.status, r.value, r.display) == (
            "ok",
            "2026-11-30",
            "30 November 2026",
        )


@pytest.mark.req("ENG-6")
def test_date_display_follows_the_field_format():
    r = parse(T.DATE, "2026-12-05", format="EEEE, d MMM yy")
    assert r.display == "Saturday, 5 Dec 26"


@pytest.mark.req("ENG-6")
def test_a_broken_author_format_does_not_crash_the_echo():
    r = parse(T.DATE, "2026-12-05", format="Q")
    assert r.status == "ok" and r.display == "5 December 2026"


@pytest.mark.req("ENG-6")
def test_date_with_control_characters_is_normalised_first():
    r = parse(T.DATE, "\x0b5/12/2026\n\x07")
    assert r.value == "2026-12-05"


# --- money ---------------------------------------------------------------------------


@pytest.mark.req("ENG-6")
@pytest.mark.parametrize(
    "text,amount,currency",
    [
        ("SGD 48,000", "48000.00", "SGD"),
        ("SGD48,000", "48000.00", "SGD"),
        ("sgd 48,000", "48000.00", "SGD"),
        ("S$48,000.50", "48000.50", "SGD"),
        ("S$ 48,000.5", "48000.50", "SGD"),
        ("48,000 SGD", "48000.00", "SGD"),
        ("48,000.50 sgd", "48000.50", "SGD"),
        ("US$1,250,000", "1250000.00", "USD"),
        ("USD 0.99", "0.99", "USD"),
        ("£12", "12.00", "GBP"),
        ("€ 1,000", "1000.00", "EUR"),
        ("RM 5", "5.00", "MYR"),
        ("A$ 7.25", "7.25", "AUD"),
        ("SGD 1000000", "1000000.00", "SGD"),
        ("SGD .5", "0.50", "SGD"),
        ("SGD 5.00", "5.00", "SGD"),
        ("SGD 5.500000", "5.50", "SGD"),  # trailing zeros beyond 2 dp change nothing
    ],
)
def test_money_with_a_currency_is_ok(text, amount, currency):
    r = parse(T.MONEY, text)
    assert (r.status, r.value, r.reason) == ("ok", money(amount, currency), None)


@pytest.mark.req("ENG-6")
def test_money_display_uses_code_style_by_default_and_the_field_format():
    assert parse(T.MONEY, "S$48,000.5").display == "SGD 48,000.50"
    assert parse(T.MONEY, "S$48,000.5", format="symbol").display == "S$48,000.50"
    assert parse(T.MONEY, "S$48,000", format="whole").display == "48,000"


@pytest.mark.req("ENG-6")
def test_bare_amount_takes_the_field_currency_or_asks():
    r = parse(T.MONEY, "48000", currency="USD")
    assert (r.status, r.value) == ("ok", money("48000.00", "USD"))
    r = parse(T.MONEY, "48000")
    assert r.status == "confirm"
    assert r.value == money("48000.00", "SGD")
    assert "currency assumed SGD" in r.reason


@pytest.mark.req("ENG-6")
def test_dollar_sign_alone_asks_which_dollar():
    r = parse(T.MONEY, "$48,000")
    assert r.status == "confirm" and r.value == money("48000.00", "SGD")
    assert "which dollar? assumed SGD" in r.reason
    r = parse(T.MONEY, "$48,000", currency="USD")
    assert r.status == "confirm" and r.value == money("48000.00", "USD")
    assert "assumed USD" in r.reason
    # a non-dollar field currency is not guessed for a dollar sign
    r = parse(T.MONEY, "$5", currency="GBP")
    assert r.value["currency"] == "SGD" and r.status == "confirm"


@pytest.mark.req("ENG-6")
def test_a_typed_currency_that_differs_from_the_field_is_flagged():
    r = parse(T.MONEY, "USD 100", currency="SGD")
    assert r.status == "confirm"
    assert r.value == money("100.00", "USD")
    assert "differs from the field's SGD" in r.reason
    assert parse(T.MONEY, "SGD 100", currency="SGD").status == "ok"


@pytest.mark.req("ENG-6")
@pytest.mark.parametrize(
    "text,needle,amount",
    [
        ("SGD 1.000,50", "'.' for thousands", "1000.50"),
        ("SGD 1.234.567,89", "'.' for thousands", "1234567.89"),
        ("SGD 1,00,000", "digit grouping", "100000.00"),
        ("SGD 12,34,567.50", "digit grouping", "1234567.50"),
        ("SGD 12,50", "decimal point", "12.50"),
        ("(SGD 5,000)", "negative", "-5000.00"),
    ],
)
def test_odd_separators_are_confirm_with_a_stated_reading(text, needle, amount):
    r = parse(T.MONEY, text)
    assert r.status == "confirm"
    assert needle in r.reason
    assert r.value["amount"] == amount


@pytest.mark.req("ENG-6")
@pytest.mark.parametrize(
    "text,amount",
    [
        ("-S$5,000", "-5000.00"),
        ("S$-5,000", "-5000.00"),
        ("SGD -5000.25", "-5000.25"),
        ("-5,000 SGD", "-5000.00"),
        ("−SGD 5", "-5.00"),  # U+2212 minus
        ("SGD 0", "0.00"),
        ("SGD 0.00", "0.00"),
        ("SGD -0", "0.00"),  # never a negative zero
        ("-SGD 0.00", "0.00"),
    ],
)
def test_negative_and_zero_amounts(text, amount):
    r = parse(T.MONEY, text)
    assert (r.status, r.value["amount"]) == ("ok", amount)


@pytest.mark.req("ENG-6")
@pytest.mark.parametrize(
    "text",
    [
        "48k",  # never guess a multiplier
        "SGD 48 thousand",
        "SGD 48 000",
        "SGD",
        "forty eight",
        "SGD 48,000.505",  # more than 2 dp: no silent rounding
        "SGD 1,2,3",
        "SGD 12,3456",
        "XYZ 100",  # unknown currency
        "SGD 100 USD",  # two currencies
        "--SGD 5",
        "-SGD -5",
        "SGD 1e5",
        "SGD 1,000,",
        "SGD 9999999999999999999",  # more than 18 integer digits
        "",
    ],
)
def test_unreadable_money_is_rejected(text):
    r = parse(T.MONEY, text)
    assert r.status == "rejected", (text, r)
    assert r.value is None and r.reason


@pytest.mark.req("ENG-6")
@pytest.mark.parametrize(
    "text,amount",
    [
        ("SGD 48.000", "48.00"),
        ("SGD 1.500", "1.50"),
        ("S$5.500", "5.50"),
        ("0.000", "0.00"),
    ],
)
def test_one_dot_and_three_digits_is_flagged_not_read_as_a_decimal_silently(
    text, amount
):
    """``48.000`` is 48 in en-SG and 48,000 in much of Europe: never ok."""
    r = parse(T.MONEY, text, currency="SGD")
    assert r.status == "confirm" and r.value["amount"] == amount
    assert "thousands separator" in r.reason
    assert parse(T.MONEY, "SGD 48.00").status == "ok"
    assert parse(T.MONEY, "SGD 1,234.500").status == "ok"  # explicit en-SG form


@pytest.mark.req("ENG-6")
def test_number_with_one_dot_and_three_digits_is_flagged_too():
    r = parse(T.NUMBER, "1.500")
    assert (r.status, r.value) == ("confirm", "1.500")
    assert parse(T.NUMBER, "1.50").status == "ok"
    assert parse(T.NUMBER, "1,234.567").status == "ok"


@pytest.mark.req("ENG-6")
def test_unknown_currency_suggests_the_known_codes():
    r = parse(T.MONEY, "XYZ 100")
    assert "SGD" in r.suggestions


@pytest.mark.req("ENG-6")
def test_money_never_uses_floats():
    r = parse(T.MONEY, "SGD 0.10")
    assert isinstance(r.value["amount"], str) and r.value["amount"] == "0.10"
    big = parse(T.MONEY, "SGD 123,456,789,012,345.67")
    assert big.value["amount"] == "123456789012345.67"


# --- numbers -------------------------------------------------------------------------


@pytest.mark.req("ENG-6")
@pytest.mark.parametrize(
    "text,value,display",
    [
        ("12", "12", "12"),
        ("12.5", "12.5", "12.5"),
        ("12.50", "12.50", "12.50"),
        ("48000", "48000", "48,000"),
        ("48,000", "48000", "48,000"),
        ("1,234,567.891", "1234567.891", "1,234,567.891"),
        ("-7", "-7", "-7"),
        ("(7)", "-7", "-7"),
        ("007", "7", "7"),
        ("0", "0", "0"),
        ("-0", "0", "0"),
        (".5", "0.5", "0.5"),
    ],
)
def test_numbers(text, value, display):
    r = parse(T.NUMBER, text)
    assert r.value == value and r.display == display
    assert r.status == ("confirm" if text == "(7)" else "ok")


@pytest.mark.req("ENG-6")
@pytest.mark.parametrize(
    "text,amount",
    [("1.000,50", "1000.50"), ("1,00,000", "100000"), ("12,5", "12.5")],
)
def test_odd_number_separators_are_confirm(text, amount):
    r = parse(T.NUMBER, text)
    assert (r.status, r.value) == ("confirm", amount)


@pytest.mark.req("ENG-6")
@pytest.mark.parametrize("text", ["twelve", "12abc", "1e5", "12%", "SGD 5", "1 000"])
def test_unreadable_numbers_are_rejected(text):
    assert parse(T.NUMBER, text).status == "rejected"


@pytest.mark.req("ENG-6")
def test_number_format_pattern():
    assert parse(T.NUMBER, "48000", format="#,##0.00").display == "48,000.00"
    assert parse(T.NUMBER, "5", format="000").display == "005"
    assert parse(T.NUMBER, "1234.5678", format="0.##").display == "1234.57"


# --- boolean, and D6 ---------------------------------------------------------------------


@pytest.mark.req("ENG-6")
@pytest.mark.parametrize(
    "text", ["yes", "Yes", "YES", "y", "Y", "true", "True", "1", " yes "]
)
def test_boolean_true_words(text):
    r = parse(T.BOOLEAN, text)
    assert (r.status, r.value, r.display) == ("ok", True, "Yes")


@pytest.mark.req("ENG-6")
@pytest.mark.parametrize("text", ["no", "No", "NO", "n", "N", "false", "False", "0"])
def test_boolean_false_words(text):
    r = parse(T.BOOLEAN, text)
    assert (r.status, r.value, r.display) == ("ok", False, "No")


@pytest.mark.req("ENG-6")
@pytest.mark.parametrize("text", ["maybe", "yep", "2", "nope", "on", "off", "t"])
def test_boolean_rejects_everything_else(text):
    r = parse(T.BOOLEAN, text)
    assert r.status == "rejected" and r.value is None
    assert r.suggestions == ["yes", "no"]


@pytest.mark.req("D6", "ENG-6")
@pytest.mark.parametrize("ftype", [T.TEXT, T.TEXT_BLOCK, T.CHOICE])
@pytest.mark.parametrize("word", ["No", "Y", "yes", "true", "0", "False", "n"])
def test_text_answers_never_become_booleans(ftype, word):
    """v3 printed ``additional_terms = "No"`` as ``False``. Text stays text."""
    kwargs = {}
    if ftype is T.CHOICE:
        kwargs["choices"] = [ChoiceSpec(key=word, label=word.upper())]
    r = parse(ftype, word, **kwargs)
    assert r.status == "ok"
    assert r.value == word
    assert isinstance(r.value, str) and not isinstance(r.value, bool)
    assert r.display == word


@pytest.mark.req("D6")
def test_text_zero_stays_the_string_zero():
    r = parse(T.TEXT, "0")
    assert r.value == "0" and r.value is not False


# --- choice -----------------------------------------------------------------------------------


@pytest.mark.req("ENG-6")
@pytest.mark.parametrize(
    "text",
    [
        "bank_transfer",
        "BANK_TRANSFER",
        "bank transfer",
        "Bank Transfer",
        "  bank   transfer ",
        "Bank_transfer",
    ],
)
def test_choice_matches_key_or_label_ignoring_case_and_spacing(choice_spec, text):
    r = parse_value(choice_spec, text, today=TODAY)
    assert (r.status, r.value) == ("ok", "bank_transfer")


@pytest.mark.req("ENG-6")
def test_choice_display_is_the_key_unless_display_is_label(choice_spec):
    assert parse_value(choice_spec, "Cheque", today=TODAY).display == "cheque"
    choice_spec.display = "label"
    assert parse_value(choice_spec, "cheque", today=TODAY).display == "Cheque"


@pytest.mark.req("ENG-6")
def test_unknown_choice_is_rejected_with_the_keys(choice_spec):
    r = parse_value(choice_spec, "wire", today=TODAY)
    assert r.status == "rejected"
    assert sorted(r.suggestions) == ["bank_transfer", "cash", "cheque"]


@pytest.mark.req("ENG-6")
def test_choice_that_matches_two_choices_is_rejected_not_guessed():
    spec = make_spec(
        T.CHOICE,
        choices=[
            ChoiceSpec(key="a", label="b"),
            ChoiceSpec(key="b", label="B2"),
            ChoiceSpec(key="c", label="b"),
        ],
    )
    r = parse_value(spec, "b", today=TODAY)
    assert (r.status, r.value) == ("ok", "b")  # an exact key beats a label
    r = parse_value(
        make_spec(
            T.CHOICE,
            choices=[ChoiceSpec(key="a", label="x"), ChoiceSpec(key="c", label="x")],
        ),
        "x",
        today=TODAY,
    )
    assert r.status == "rejected" and r.suggestions == ["a", "c"]


@pytest.mark.req("ENG-6")
def test_choice_with_no_choices_is_rejected():
    r = parse(T.CHOICE, "x")
    assert r.status == "rejected" and "no choices" in r.reason


# --- text, email, block ------------------------------------------------------------------------


@pytest.mark.req("ENG-6", "ENG-3")
def test_text_is_one_line():
    r = parse(T.TEXT, "  Baker &\nFinch\tLLP \x07 ")
    assert r.value == "Baker & Finch LLP"


@pytest.mark.req("ENG-6", "ENG-3")
def test_text_block_keeps_line_breaks():
    r = parse(T.TEXT_BLOCK, "Line one\r\nLine two\x0bLine three\n\n")
    assert r.value == "Line one\nLine two\nLine three"


@pytest.mark.req("ENG-6")
def test_eleven_thousand_character_text_value_is_accepted_whole():
    long = ("The Receiving Party shall keep it confidential. " * 300)[:11_000]
    assert len(long) == 11_000
    for ftype in (T.TEXT, T.TEXT_BLOCK):
        r = parse(ftype, long)
        assert r.status == "ok" and r.value == long.strip()
        assert len(r.value) >= 10_999 and r.display == r.value


@pytest.mark.req("ENG-6")
def test_value_over_the_cap_is_rejected():
    r = parse(T.TEXT_BLOCK, "x" * 200_001)
    assert r.status == "rejected" and "200,000" in r.reason
    assert parse(T.TEXT_BLOCK, "x" * 200_000).status == "ok"


@pytest.mark.req("ENG-6")
@pytest.mark.parametrize("ftype", list(T))
def test_empty_value_is_rejected_for_every_type(ftype):
    r = parse(ftype, " \n\x07 ")
    assert r.status == "rejected" and r.value is None


@pytest.mark.req("ENG-6", "ENG-3")
@pytest.mark.parametrize("bad", ["Mu�ller", "a\x00b"])
def test_encoding_loss_is_rejected_with_the_resend_hint(bad):
    r = parse(T.TEXT, bad)
    assert r.status == "rejected" and "re-send via --in" in r.reason


@pytest.mark.req("ENG-6", "ENG-3")
def test_question_mark_between_letters_is_confirm_not_ok():
    r = parse(T.TEXT, "M?ller Pte Ltd")
    assert r.status == "confirm" and r.value == "M?ller Pte Ltd"
    assert "possible encoding loss: re-send via --in" in r.reason
    assert parse(T.TEXT, "Are you sure?").status == "ok"
    assert parse(T.TEXT, "Müller Pte Ltd").status == "ok"


@pytest.mark.req("ENG-6")
@pytest.mark.parametrize(
    "text,value",
    [
        ("a@b.com", "a@b.com"),
        ("A@Example.COM", "A@example.com"),  # domain lower-cased, local part kept
        ("first.last+tag@Sub.Example.Co.UK", "first.last+tag@sub.example.co.uk"),
    ],
)
def test_email_ok(text, value):
    r = parse(T.EMAIL, text)
    assert (r.status, r.value) == ("ok", value)


@pytest.mark.req("ENG-6")
@pytest.mark.parametrize(
    "text",
    [
        "a@b",
        "a@@b.com",
        "a@b@c.com",
        "@b.com",
        "a@.com",
        "a@b.",
        "a b@c.com",
        "no-at-sign",
        "a@b..com",
        "mailto:a@b",
    ],
)
def test_email_rejected(text):
    assert parse(T.EMAIL, text).status == "rejected"


@pytest.mark.req("ENG-6")
def test_list_fields_are_not_parsed_as_values():
    assert parse(T.LIST, "x").status == "rejected"


@pytest.mark.req("ENG-6")
def test_non_en_sg_locale_still_parses_as_en_sg():
    r = parse_value(make_spec(T.DATE), "5/12/2026", today=TODAY, locale="en-US")
    assert r.value == "2026-12-05" and r.status == "confirm"


# --- defaults --------------------------------------------------------------------------------


@pytest.mark.req("ENG-6")
def test_resolve_default():
    assert (
        resolve_default(make_spec(T.DATE, default="today"), today=TODAY) == "2026-11-30"
    )
    assert (
        resolve_default(make_spec(T.DATE, default="2026-12-05"), today=TODAY)
        == "2026-12-05"
    )
    assert resolve_default(make_spec(T.TEXT), today=TODAY) is None
    assert resolve_default(make_spec(T.TEXT, default="No"), today=TODAY) == "No"
    assert resolve_default(make_spec(T.BOOLEAN, default="no"), today=TODAY) is False
    assert resolve_default(make_spec(T.BOOLEAN, default=True), today=TODAY) is True
    assert resolve_default(
        make_spec(T.MONEY, default="5000", currency="SGD"), today=TODAY
    ) == money("5000.00")
    assert resolve_default(make_spec(T.NUMBER, default=12), today=TODAY) == "12"
    assert resolve_default(
        make_spec(T.MONEY, default={"amount": "5", "currency": "USD"}), today=TODAY
    ) == money("5.00", "USD")


@pytest.mark.req("ENG-6")
@pytest.mark.parametrize(
    "ftype,default", [(T.DATE, "next week"), (T.MONEY, "lots"), (T.BOOLEAN, "maybe")]
)
def test_unreadable_default_raises_rather_than_guessing(ftype, default):
    with pytest.raises(ValueError):
        resolve_default(make_spec(ftype, default=default), today=TODAY)
