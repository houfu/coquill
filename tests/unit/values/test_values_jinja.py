"""The wrappers and filters inside a real (vendored) Jinja environment: the
expression and print semantics of DESIGN.md §5.2 as the renderer will see
them. The production environment belongs to WP-A2; this one is just enough to
prove values/ behaves under Jinja."""

from __future__ import annotations

import datetime as dt

import pytest

from coquill_engine.errors import RenderError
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
from coquill_engine.values.filters import FILTERS

jinja2 = pytest.importorskip("jinja2")


def env(autoescape=True):
    e = jinja2.Environment(
        autoescape=autoescape, finalize=finalize, undefined=jinja2.StrictUndefined
    )
    e.filters.clear()
    e.filters.update(FILTERS)
    return e


def w(spec_type, canonical, mark=False, fmt=None, **kw):
    return wrap(spec_type, canonical, fmt=fmt, label="Field", mark=mark, **kw)


def render(src, autoescape=True, **ctx):
    return env(autoescape).from_string(src).render(**ctx)


@pytest.mark.req("ENG-6", "ENG-10")
def test_prints_display_but_compares_canonical():
    ctx = dict(
        eff=w("date", "2026-12-05"),
        sig=w("date", "2026-12-01"),
        fee=w("money", {"amount": "48000", "currency": "SGD"}),
        n=w("number", "12.5"),
        law=w("choice", "singapore"),
        flag=w("boolean", False),
    )
    assert render("{{ eff }}", **ctx) == "5 December 2026"
    assert render("{{ eff|date('d/M/yy') }}", **ctx) == "5/12/26"
    assert (
        render("{% if eff > sig %}later{% else %}earlier{% endif %}", **ctx) == "later"
    )
    assert render("{% if eff == '2026-12-05' %}y{% endif %}", **ctx) == "y"
    assert (
        render("{{ fee }} / {{ fee|money('symbol') }}", **ctx)
        == "SGD 48,000.00 / S$48,000.00"
    )
    assert render("{% if fee > 1000 %}y{% endif %}", **ctx) == "y"
    assert (
        render("{% if fee >= 48000.0 and fee < 48000.01 %}y{% endif %}", **ctx) == "y"
    )  # float literals
    assert render("{% if n == 12.5 %}y{% endif %}", **ctx) == "y"
    assert render("{% if law in ['singapore', 'england'] %}y{% endif %}", **ctx) == "y"
    assert (
        render("{% if law == 'singapore' %}y{% endif %}{{ law }}", **ctx)
        == "ysingapore"
    )
    assert render("{{ flag }}{% if flag %}T{% else %}F{% endif %}", **ctx) == "NoF"
    assert render("{{ fee|in_words('money')|capitalize }}", **ctx) == (
        "Forty-eight thousand singapore dollars"
    )


@pytest.mark.req("D6")
def test_text_no_stays_no_in_the_document():
    """v3 rendered ``additional_terms = "No"`` as ``False``."""
    t = w("text", "No")
    assert render("Terms: {{ t }}", t=t) == "Terms: No"
    assert render("{{ t == 'No' }}", t=t) == "Yes"


@pytest.mark.req("ENG-6")
def test_skipped_is_falsy_and_prints_nothing():
    ctx = dict(s=skipped(), t=w("text", "x"))
    assert render("[{{ s }}]", **ctx) == "[]"
    assert render("{% if s %}y{% else %}n{% endif %}", **ctx) == "n"
    assert render("{% if not s %}y{% endif %}", **ctx) == "y"
    assert render("[{{ s|date }}{{ s|upper }}{{ s|length }}]", **ctx) == "[0]"
    assert render("{% if s == t %}y{% else %}n{% endif %}", **ctx) == "n"


@pytest.mark.req("ENG-6")
def test_pending_prints_in_draft_and_gates_tests():
    p = pending("Closing date")
    assert (
        render("{{ p }} {{ p|date }}", p=p)
        == "[PENDING: Closing date] [PENDING: Closing date]"
    )
    with pytest.raises(PendingGate):
        render("{% if p %}y{% endif %}", p=p)
    with pytest.raises(PendingGate):
        render("{% if p > '2026-01-01' %}y{% endif %}", p=p)


@pytest.mark.req("D5")
def test_none_and_undefined_never_print_blank():
    with pytest.raises(RenderError):
        render("{{ x }}", x=None)
    with pytest.raises(jinja2.UndefinedError):
        render("{{ nope }}")
    with pytest.raises(RenderError):
        render("{{ items[0].name }}", items=[{"name": None}])


@pytest.mark.req("D4", "GEN-13")
def test_autoescape_escapes_display_and_keeps_the_sentinels():
    t = w("text", "Baker & <Finch>", mark=True)
    out = render("{{ t }}", t=t)
    assert out == f"{MARK_START}Baker &amp; &lt;Finch&gt;{MARK_END}"
    assert (
        render("{{ t }}", autoescape=False, t=t)
        == f"{MARK_START}Baker & <Finch>{MARK_END}"
    )


@pytest.mark.req("GEN-13")
def test_the_mark_changes_only_the_printed_output():
    """Same template, same answers: tests and lengths are identical with and
    without the mark; only the printed text gains the sentinels."""
    src = (
        "{% if name == 'Acme' and name|length == 4 and eff > '2026-01-01' "
        "and fee > 10 and law in ['siac'] and name %}"
        "{{ name|upper }}|{{ eff|date('d MMM') }}|{{ fee|money('plain') }}|"
        "{{ law }}|{{ items|join(', ', ' and ', 'n') }}|{{ items|length }}"
        "|{{ n|plural('day', 'days') }}{% else %}CLOSED{% endif %}"
    )

    def ctx(mark):
        return dict(
            name=w("text", "Acme", mark),
            eff=w("date", "2026-12-05", mark),
            fee=w("money", {"amount": "48000", "currency": "SGD"}, mark),
            law=w("choice", "siac", mark),
            n=w("number", "3", mark),
            items=[{"n": w("text", "A", mark)}, {"n": w("text", "B", mark)}],
        )

    plain, marked = render(src, **ctx(False)), render(src, **ctx(True))
    assert plain == "ACME|5 Dec|48,000.00|siac|A and B|2|days"
    assert MARK_START not in plain and "CLOSED" not in marked
    assert marked.replace(MARK_START, "").replace(MARK_END, "") == plain
    # every printed value except the plain count (a bare int) is wrapped
    assert marked.count(MARK_START) == marked.count(MARK_END) == 6


@pytest.mark.req("ENG-10")
def test_filters_work_on_loop_items():
    items = [
        {"title": w("text", "Survey"), "due": w("date", "2026-12-05")},
        {"title": w("text", "Report"), "due": w("date", "2027-01-31")},
    ]
    src = "{% for m in items %}{{ loop.index|ordinal }} {{ m.title }} {{ m.due|date('d MMM yyyy') }}{% if not loop.last %}; {% endif %}{% endfor %}"
    assert render(src, items=items) == "1st Survey 5 Dec 2026; 2nd Report 31 Jan 2027"
    assert (
        render("{{ items|length }} {{ items|plural('item', 'items') }}", items=items)
        == "2 items"
    )


@pytest.mark.req("ENG-6")
def test_a_marked_text_value_is_a_str_for_jinja_tests():
    assert render("{{ 'cm' in t }}{{ t|length }}", t=TextValue("Acme", True)) == "Yes4"
    assert dt.date  # keep the import used


@pytest.mark.req("ENG-6", "ENG-10")
def test_raw_integers_print_plain_but_number_fields_get_separators():
    xs = list(range(1000))
    n = w("number", "1000")
    out = render(
        "{{ xs|length }}|{% for x in xs %}{% if loop.last %}{{ loop.index }}"
        "{% endif %}{% endfor %}|{{ n }}|{{ n|length }}",
        xs=xs,
        n=n,
    )
    assert out == "1000|1000|1,000|5"
