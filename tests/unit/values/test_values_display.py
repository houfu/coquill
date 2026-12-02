"""Display wrappers, finalize, skipped/pending and the review-copy mark
(DESIGN.md §5.2; ENG-6, GEN-13, D5)."""

from __future__ import annotations

import copy
import datetime as dt
import pickle
from decimal import Decimal

import pytest

from coquill_engine.errors import RenderError
from coquill_engine.schema.compiled import ChoiceSpec
from coquill_engine.values.display import (
    MARK_END,
    MARK_START,
    BoolValue,
    ChoiceValue,
    DateValue,
    MoneyValue,
    NumberValue,
    PendingGate,
    PendingValue,
    SkippedValue,
    TextValue,
    finalize,
    pending,
    skipped,
    validate_format,
    wrap,
)

D = dt.date


def w(spec_type, canonical, fmt=None, mark=False, **kw):
    return wrap(spec_type, canonical, fmt=fmt, label="Field", mark=mark, **kw)


# --- wrap and display ---------------------------------------------------------------


@pytest.mark.req("ENG-6")
def test_wrap_builds_each_wrapper_with_canonical_and_display():
    d = w("date", "2026-12-05")
    assert isinstance(d, DateValue) and d.canonical == D(2026, 12, 5)
    assert str(d) == "5 December 2026"
    m = w("money", {"amount": "48000", "currency": "SGD"})
    assert isinstance(m, MoneyValue) and m.canonical == (Decimal("48000.00"), "SGD")
    assert str(m) == "SGD 48,000.00"
    n = w("number", "48000")
    assert isinstance(n, NumberValue) and n.canonical == Decimal("48000")
    assert str(n) == "48,000"
    b = w("boolean", True)
    assert (
        isinstance(b, BoolValue)
        and str(b) == "Yes"
        and str(w("boolean", False)) == "No"
    )
    c = w("choice", "bank_transfer")
    assert isinstance(c, ChoiceValue) and str(c) == "bank_transfer"
    for t in ("text", "text_block", "email"):
        v = w(t, "x")
        assert type(v) is TextValue and v == "x"


@pytest.mark.req("ENG-6")
def test_wrap_accepts_python_objects_too():
    assert w("date", D(2026, 12, 5)).canonical == D(2026, 12, 5)
    assert w("money", (Decimal("1"), "USD")).canonical == (Decimal("1.00"), "USD")
    assert w("number", Decimal("2.5")).canonical == Decimal("2.5")
    assert w("boolean", "true").canonical is True


@pytest.mark.req("ENG-6")
def test_wrap_formats():
    assert str(w("date", "2026-12-05", "d MMM yyyy")) == "5 Dec 2026"
    assert str(w("money", {"amount": "5", "currency": "SGD"}, "symbol")) == "S$5.00"
    assert str(w("number", "1234.5", "#,##0.00")) == "1,234.50"
    with pytest.raises(ValueError):
        w("money", {"amount": "5", "currency": "SGD"}, "banana")
    with pytest.raises(ValueError):
        w("date", "2026-12-05", "Q")
    with pytest.raises(TypeError):
        w("boolean", "maybe")
    with pytest.raises(ValueError):
        w("nonsense", "x")


@pytest.mark.req("ENG-6")
def test_validate_format_reports_unusable_formats():
    assert validate_format("date", "d MMM yyyy") is None
    assert validate_format("date", None) is None
    assert "Q" in validate_format("date", "Q")
    assert validate_format("money", "symbol") is None
    assert validate_format("money", "euros") is not None
    assert validate_format("number", "#,##0.0") is None
    assert validate_format("number", "abc") is not None
    assert validate_format("text", "anything") is None


@pytest.mark.req("ENG-6")
def test_choice_label_display_needs_and_uses_the_choices():
    choices = [ChoiceSpec(key="siac", label="SIAC arbitration")]
    c = w("choice", "siac", display_mode="label", choices=choices)
    assert str(c) == "SIAC arbitration" and c == "siac"  # still compares by key
    other = w("choice", "ad_hoc", display_mode="label", choices=choices)
    assert str(other) == "ad_hoc"  # open choice: not in the list, prints the key
    with pytest.raises(ValueError):
        w("choice", "siac", display_mode="label")


# --- comparisons: canonical inside ------------------------------------------------------


@pytest.mark.req("ENG-6")
def test_dates_compare_as_dates_and_equal_their_iso_string():
    a, b = w("date", "2026-12-05"), w("date", "2026-12-10")
    assert (
        a < b
        and b > a
        and a <= a
        and a >= a
        and a != b
        and a == w("date", "2026-12-05")
    )
    assert a == "2026-12-05" and a != "2026-12-06"
    assert a == D(2026, 12, 5) and a < D(2027, 1, 1)
    assert a < "2026-12-06" and a >= "2026-12-05"
    assert a != "5 December 2026"  # display text is not the value
    assert bool(a) is True
    assert {a: 1}[w("date", "2026-12-05")] == 1
    with pytest.raises(TypeError):
        a < "5 December 2026"
    with pytest.raises(TypeError):
        a < 5
    assert a != 5


@pytest.mark.req("ENG-6")
def test_money_compares_on_amount_and_refuses_mixed_currencies():
    sgd = w("money", {"amount": "48000", "currency": "SGD"})
    big = w("money", {"amount": "50000.50", "currency": "SGD"})
    usd = w("money", {"amount": "48000", "currency": "USD"})
    assert (
        sgd < big
        and big > sgd
        and sgd == w("money", {"amount": "48000.00", "currency": "SGD"})
    )
    assert sgd > 1000 and sgd == 48000 and sgd < 48000.5 and sgd >= Decimal("48000")
    assert 1000 < sgd  # reflected
    for op in ("__eq__", "__ne__", "__lt__", "__ge__"):
        with pytest.raises(TypeError):
            getattr(sgd, op)(usd)
    assert bool(w("money", {"amount": "0", "currency": "SGD"})) is False
    assert bool(sgd) is True
    assert sgd != "48000"  # a string is not an amount
    assert sgd != True  # noqa: E712  (a bool is not an amount)


@pytest.mark.req("ENG-6")
def test_numbers_compare_as_decimals():
    n = w("number", "12.50")
    assert n == 12.5 and n == Decimal("12.5") and n > 12 and n < 13.1 and n != 12
    assert n == w("number", "12.5")
    assert not (w("number", "0")) and n
    assert n != "12.5" and n != True  # noqa: E712
    assert w("number", "0.1") == Decimal("0.1") and w("number", "0.1") == 0.1


@pytest.mark.req("ENG-6")
def test_booleans_and_choices():
    yes, no = w("boolean", True), w("boolean", False)
    assert yes and not no and yes == True and no == False  # noqa: E712
    assert yes != no and yes != "Yes" and yes != 1
    with pytest.raises(TypeError):
        yes < no
    c = w("choice", "siac")
    assert c == "siac" and c != "icc" and c != "SIAC"
    assert c in ["siac", "icc"] and c not in ["icc"]
    assert c and w("choice", "x") == w("choice", "x")
    with pytest.raises(TypeError):
        c < "z"


@pytest.mark.req("ENG-6")
def test_text_value_is_a_str():
    t = TextValue("Acme")
    assert isinstance(t, str) and t == "Acme" and "cm" in t and len(t) == 4
    assert t.upper() == "ACME" and not TextValue("") and TextValue("0")
    assert hash(t) == hash("Acme") and {t: 1}["Acme"] == 1


# --- skipped and pending ------------------------------------------------------------------------


@pytest.mark.req("ENG-6", "GEN-13")
def test_skipped_prints_empty_is_falsy_and_equals_nothing():
    s = skipped()
    assert isinstance(s, SkippedValue)
    assert str(s) == "" and not s and s.canonical is None
    assert finalize(s) == ""
    for other in (None, 0, False, "skipped", "x", D(2026, 1, 1), skipped()):
        assert (s == other) is False and (s != other) is False
        assert (other == s) is False and (other != s) is False
    # the one exception (DESIGN §24 RC2): a skipped value equals ''
    assert (s == "") is True and (s != "") is False
    assert ("" == s) is True and ("" != s) is False
    assert (s == w("number", "0")) is False and (s == w("boolean", False)) is False
    assert hash(s) == hash(skipped())


@pytest.mark.req("ENG-6", "GEN-13")
def test_a_marked_skipped_value_still_prints_nothing():
    assert finalize(skipped(mark=True)) == ""
    assert finalize(w("skipped", None, mark=True)) == ""


@pytest.mark.req("ENG-6")
def test_pending_prints_its_label_and_gates_every_test():
    p = pending("Closing date")
    assert isinstance(p, PendingValue)
    assert str(p) == "[PENDING: Closing date]"
    assert finalize(p) == "[PENDING: Closing date]"
    assert finalize(w("pending", None)) == "[PENDING: Field]"
    for test in (
        lambda: bool(p),
        lambda: p == 1,
        lambda: p != 1,
        lambda: p < 1,
        lambda: p >= 1,
        lambda: 1 == p,
        lambda: p in [1, 2],
        lambda: not p,
    ):
        with pytest.raises(PendingGate):
            test()
    assert hash(p) == hash(pending("Closing date"))


@pytest.mark.req("ENG-6", "GEN-13")
def test_pending_is_highlighted_in_the_review_copy():
    assert finalize(pending("X", mark=True)) == f"{MARK_START}[PENDING: X]{MARK_END}"


# --- finalize --------------------------------------------------------------------------------------


@pytest.mark.req("ENG-6")
def test_finalize_prints_display_not_canonical():
    assert finalize(w("date", "2026-12-05")) == "5 December 2026"
    assert finalize(w("money", {"amount": "9", "currency": "SGD"}, "plain")) == "9.00"
    assert finalize("plain") == "plain"
    assert type(finalize(TextValue("t"))) is str


@pytest.mark.req("D5")
def test_none_reaching_finalize_raises_never_blank():
    with pytest.raises(RenderError):
        finalize(None)


@pytest.mark.req("D5", "ENG-6")
def test_finalize_prints_raw_computed_values_in_default_formats():
    assert finalize(True) == "Yes" and finalize(False) == "No"
    assert finalize(48000) == "48000"
    assert finalize(Decimal("1234.50")) == "1234.50"
    assert finalize(12.5) == "12.5"
    assert finalize(D(2026, 12, 5)) == "5 December 2026"
    for bad in ([1], (1,), {"a": 1}, {1}):
        with pytest.raises(TypeError):
            finalize(bad)
    with pytest.raises(TypeError):
        finalize(dt.datetime(2026, 1, 1))
    sentinel = object()
    assert finalize(sentinel) is sentinel  # Jinja's Undefined must reach Jinja


@pytest.mark.req("D4")
def test_wrappers_have_no_html_so_autoescape_applies():
    for v in (w("date", "2026-12-05"), TextValue("<b>"), skipped(), pending("x")):
        assert not hasattr(v, "__html__")


# --- the review-copy mark (GEN-13 support) ---------------------------------------------------------------


def _pair(spec_type, canonical, fmt=None, **kw):
    return w(spec_type, canonical, fmt, mark=False, **kw), w(
        spec_type, canonical, fmt, mark=True, **kw
    )


CASES = [
    ("text", "Acme Pte Ltd"),
    ("text_block", "a\nb"),
    ("email", "a@b.com"),
    ("date", "2026-12-05"),
    ("money", {"amount": "48000", "currency": "SGD"}),
    ("number", "12.5"),
    ("boolean", True),
    ("choice", "siac"),
]


@pytest.mark.req("GEN-13", "ENG-6")
@pytest.mark.parametrize("spec_type,canonical", CASES)
def test_mark_wraps_only_the_final_output(spec_type, canonical):
    plain, marked = _pair(spec_type, canonical)
    shown = finalize(plain)
    assert shown and MARK_START not in shown
    assert finalize(marked) == MARK_START + shown + MARK_END
    # str() is identical with and without the mark: the sentinels exist only in finalize
    assert str(plain) == str(marked) == shown


@pytest.mark.req("GEN-13", "ENG-6")
@pytest.mark.parametrize("spec_type,canonical", CASES)
def test_mark_changes_no_comparison_length_truthiness_or_hash(spec_type, canonical):
    plain, marked = _pair(spec_type, canonical)
    assert plain == marked and marked == plain and not (plain != marked)
    assert bool(plain) == bool(marked)
    assert hash(plain) == hash(marked)
    assert len(str(plain)) == len(str(marked))
    assert marked.mark is True and plain.mark is False
    assert (marked <= plain) if spec_type in ("date", "money", "number") else True


@pytest.mark.req("GEN-13")
def test_marked_text_value_is_still_equal_and_the_same_length():
    a, b = TextValue("Acme", False), TextValue("Acme", True)
    assert a == b == "Acme" and len(b) == 4 and bool(b) and hash(a) == hash(b)
    assert "cm" in b and b.mark and not a.mark
    assert finalize(b) == MARK_START + "Acme" + MARK_END
    assert finalize(a) == "Acme"


@pytest.mark.req("GEN-13")
def test_mark_survives_copy_and_pickle():
    b = TextValue("Acme", True)
    assert (
        copy.copy(b).mark
        and copy.deepcopy(b).mark
        and pickle.loads(pickle.dumps(b)).mark
    )
    assert not pickle.loads(pickle.dumps(TextValue("x"))).mark


@pytest.mark.req("GEN-13")
def test_marked_empty_text_does_not_print_empty_sentinels():
    assert finalize(TextValue("", True)) == ""


@pytest.mark.req("GEN-13", "ENG-3")
def test_a_value_cannot_forge_the_sentinels():
    """Sentinels in an answer are stripped on the way in (normalise), so the
    only sentinels in the output are the ones finalize adds."""
    from coquill_engine.schema.common import FieldType
    from coquill_engine.values.normalise import normalise

    assert normalise(f"a{MARK_START}b{MARK_END}", FieldType.TEXT).text == "ab"


ALL_WRAPPED = [
    ("text", "x"),
    ("date", "2026-12-05"),
    ("money", {"amount": "5", "currency": "SGD"}),
    ("number", "5"),
    ("boolean", True),
    ("choice", "a"),
]


@pytest.mark.req("ENG-6", "GEN-13")
@pytest.mark.parametrize("spec_type,canonical", ALL_WRAPPED)
def test_every_comparison_with_skipped_is_false_both_sides(spec_type, canonical):
    v, s = w(spec_type, canonical), skipped()
    for a, b in ((v, s), (s, v)):
        assert (a < b) is False and (a <= b) is False
        assert (a > b) is False and (a >= b) is False
        assert (a == b) is False and (a != b) is False
        assert (a in [b]) is False and (b in [a]) is False
    s2 = skipped()
    for op in ("__lt__", "__le__", "__gt__", "__ge__", "__eq__", "__ne__"):
        assert getattr(s, op)(s2) is False
    assert (s in [s2]) is False and (s2 in [s]) is False
    assert not s


@pytest.mark.req("ENG-6")
def test_raw_values_order_against_skipped_as_false():
    s = skipped()
    for raw in (3, 2.5, Decimal("1"), "x", D(2026, 1, 1)):
        assert (raw < s) is False and (raw > s) is False
        assert (s < raw) is False and (s >= raw) is False


@pytest.mark.req("ENG-6")
def test_skipped_in_a_jinja_if_closes_the_branch_instead_of_failing():
    jinja2 = pytest.importorskip("jinja2")
    env = jinja2.Environment(finalize=finalize, undefined=jinja2.StrictUndefined)
    src = "{% if a > b %}Y{% else %}N{% endif %}{% if a < b %}Y{% else %}N{% endif %}"
    out = env.from_string(src).render(a=w("date", "2026-12-05"), b=skipped())
    assert out == "NN"


@pytest.mark.req("ENG-6")
def test_two_skipped_values_in_a_jinja_if_never_match():
    jinja2 = pytest.importorskip("jinja2")
    env = jinja2.Environment(finalize=finalize, undefined=jinja2.StrictUndefined)
    src = (
        "{% if a == b %}EQ{% endif %}{% if a != b %}NE{% endif %}"
        "{% if a < b %}LT{% endif %}{% if a >= b %}GE{% endif %}"
        "{% if a in [b] %}IN{% endif %}{% if not a %}FALSY{% endif %}[{{ a }}]"
    )
    assert env.from_string(src).render(a=skipped(), b=skipped()) == "FALSY[]"
