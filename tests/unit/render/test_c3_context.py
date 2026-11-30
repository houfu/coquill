"""The one context (DESIGN.md §5.2): the state x mode table, defaults,
closed branches, computed values (ENG-10)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from c3_helpers import compile_docx, entry, job_with, make_docx
from coquill_engine.errors import IncompleteError, RenderError
from coquill_engine.render.context import answered, build_context, resolve
from coquill_engine.schema.job import SourceKind, ValueState
from coquill_engine.values import display as d

PARAS = [
    "Client: {{ client_name }}",
    "Notes: {{ notes }}",
    "{% if include_bank %}Bank: {{ bank_name }}{% endif %}",
    "{% if include_bank %}{% if bank_is_local %}Local: {{ local_code }}{% endif %}"
    "{% endif %}",
    "Law: {{ governing_law }}",
]
OVERLAY = """coquill: 3
fields:
  notes: {required: false}
  governing_law: {default: Singapore}
"""


@pytest.fixture(autouse=True)
def _now(monkeypatch):
    monkeypatch.setenv("COQUILL_NOW", "2026-12-01T09:30:00Z")


@pytest.fixture
def compiled(tmp_path):
    return compile_docx(make_docx(tmp_path / "t.docx", PARAS), OVERLAY, tmp=tmp_path)


def pend(reason="not known yet"):
    return entry(None, state=ValueState.PENDING, reason=reason)


@pytest.mark.req("ENG-3", "D5")
def test_state_by_mode_table(compiled):
    job = job_with(
        {
            "client_name": "Acme",
            "notes": entry(None, state=ValueState.SKIPPED),
            "include_bank": True,
            "bank_name": entry(
                "DBS", state=ValueState.NEEDS_CONFIRM, kind=SourceKind.SUGGESTED
            ),
            "bank_is_local": pend(),
        }
    )
    gate = build_context(job, compiled, mode="gate")
    assert isinstance(gate["client_name"], d.TextValue)
    assert isinstance(gate["notes"], d.SkippedValue) and str(gate["notes"]) == ""
    assert "bank_name" not in gate and "bank_is_local" not in gate  # unanswered
    assert str(gate["governing_law"]) == "Singapore"  # author default
    assert "local_code" not in gate

    draft = build_context(job, compiled, mode="draft")
    assert str(draft["bank_name"]) == "[PENDING: Bank name]"  # needs_confirm
    assert isinstance(draft["bank_is_local"], d.PendingValue)
    assert str(draft["local_code"]) == "[PENDING: Local code]"  # missing

    with pytest.raises(IncompleteError) as exc:
        build_context(job, compiled, mode="final")
    reasons = {g["field"]: g["reason"] for g in exc.value.details["gaps"]}
    assert reasons == {"bank_name": "confirm", "bank_is_local": "pending"}


@pytest.mark.req("ENG-3", "D5")
def test_answered_has_defaults_and_skips_and_never_closed_values(compiled):
    job = job_with(
        {
            "client_name": "Acme",
            "notes": entry(None, state=ValueState.SKIPPED),
            "include_bank": False,
            "bank_name": "DBS",  # kept in the job, but its branch is closed
            "bank_is_local": True,
        }
    )
    got = answered(job, compiled)
    assert {"client_name", "notes", "include_bank", "governing_law"} <= got
    assert "bank_name" not in got and "bank_is_local" not in got
    res = resolve(job, compiled, mode="final")
    assert {"bank_name", "bank_is_local", "local_code"} <= res.closed
    assert "bank_name" not in res.context  # StrictUndefined would catch a print
    # without the compiled template only the job's own entries are known
    assert answered(job) == {
        "client_name",
        "notes",
        "include_bank",
        "bank_name",
        "bank_is_local",
    }


@pytest.mark.req("ENG-3", "D5")
def test_optional_without_entry_is_skipped_not_blank_or_none(compiled):
    job = job_with({"client_name": "Acme", "include_bank": False})
    ctx = build_context(job, compiled, mode="final")
    assert isinstance(ctx["notes"], d.SkippedValue)
    assert job.scalars.get("notes") is None  # not written back


@pytest.mark.req("ENG-3", "GEN-13")
def test_mark_sets_review_sentinels_on_every_value(compiled):
    job = job_with({"client_name": "Acme", "include_bank": False})
    ctx = build_context(job, compiled, mode="final", mark=True)
    assert d.finalize(ctx["client_name"]) == d.MARK_START + "Acme" + d.MARK_END
    assert d.finalize(ctx["governing_law"]).startswith(d.MARK_START)
    plain = build_context(job, compiled, mode="final")
    assert d.finalize(plain["client_name"]) == "Acme"


@pytest.mark.req("ENG-3")
def test_item_when_is_evaluated_per_item(tmp_path):
    template = make_docx(
        tmp_path / "t.docx",
        [
            "{%p for m in milestones %}",
            "{{ m.title }}{% if m.paid %} paid on {{ m.paid_on }}{% endif %}",
            "{%p endfor %}",
        ],
    )
    compiled = compile_docx(
        template,
        "coquill: 3\nfields:\n  milestones:\n    fields:\n      paid_on: {type: date}\n",
        tmp=tmp_path,
    )
    job = job_with(
        lists={
            "milestones": [
                {"title": "One", "paid": True, "paid_on": "2026-01-05"},
                {"title": "Two", "paid": False, "paid_on": "2026-02-05"},
            ]
        }
    )
    res = resolve(job, compiled, mode="final")
    assert "milestones[2].paid_on" in res.closed
    assert "milestones[1].paid_on" not in res.closed
    from coquill_engine.render.context import item_fields

    rows = res.context["milestones"]
    assert str(rows[0].paid_on) == "5 January 2026"
    assert "paid_on" not in item_fields(rows[1])


# --- computed values (ENG-10) ---------------------------------------------------

COMPUTED = """coquill: 3
fields:
  fee: {type: money, currency: SGD}
  hours: {type: number}
computed:
  gst: {expr: "fee * 0.09", type: money}
  total: {expr: "fee + gst", type: money}
  per_hour: {expr: "fee / hours", type: money}
  doubled: "hours * 2"
  count: "items|length"
"""
COMPUTED_PARAS = [
    "Fee {{ fee }} GST {{ gst }} Total {{ total }} Hourly {{ per_hour }}",
    "Hours {{ hours }} doubled {{ doubled }} count {{ count }}",
    "{%p for it in items %}",
    "{{ it.name }}",
    "{%p endfor %}",
]


@pytest.fixture
def comp(tmp_path):
    return compile_docx(
        make_docx(tmp_path / "c.docx", COMPUTED_PARAS), COMPUTED, tmp=tmp_path
    )


@pytest.mark.req("ENG-10")
def test_computed_values_in_declaration_order_over_canonical_values(comp):
    assert list(comp.computed) == ["gst", "total", "per_hour", "doubled", "count"]
    job = job_with(
        {"fee": {"amount": "48000.00", "currency": "SGD"}, "hours": "120"},
        lists={"items": [{"name": "a"}, {"name": "b"}]},
    )
    ctx = build_context(job, comp, mode="final")
    assert isinstance(ctx["gst"], d.MoneyValue)
    assert ctx["gst"].canonical == (Decimal("4320.00"), "SGD")
    assert str(ctx["total"]) == "SGD 52,320.00"  # reads the earlier computed
    assert str(ctx["per_hour"]) == "SGD 400.00"
    assert d.finalize(ctx["doubled"]) == "240"
    assert ctx["count"] == 2
    assert "gst" in answered(job, comp)  # rules can read computed names


@pytest.mark.req("ENG-10")
def test_computed_reading_a_pending_value_is_pending(comp):
    job = job_with(
        {"fee": entry(None, state=ValueState.PENDING), "hours": "10"},
        lists={"items": []},
    )
    draft = build_context(job, comp, mode="draft")
    assert isinstance(draft["gst"], d.PendingValue)
    assert isinstance(draft["total"], d.PendingValue)
    assert str(draft["doubled"]) == "20"
    gate = build_context(job, comp, mode="gate")
    assert "gst" not in gate and "total" not in gate
    assert "gst" not in answered(job, comp)


@pytest.mark.req("ENG-10")
def test_computed_division_by_zero_is_a_render_error_naming_it(comp):
    job = job_with(
        {"fee": {"amount": "100.00", "currency": "SGD"}, "hours": "0"},
        lists={"items": []},
    )
    with pytest.raises(RenderError) as exc:
        build_context(job, comp, mode="final")
    assert "per_hour" in exc.value.message
    # interview time: the value is simply not available yet
    assert "per_hour" not in build_context(job, comp, mode="gate")


@pytest.mark.req("ENG-10")
def test_wrappers_are_unwrapped_before_arithmetic(comp):
    """A wrapper has no arithmetic; the computed expression sees Decimal, so
    ``fee * 0.09`` (a Jinja float literal) is exact."""
    from coquill_engine.render.context import Num, unwrap

    fee = d.wrap("money", {"amount": "0.10", "currency": "SGD"}, fmt=None, label="Fee")
    with pytest.raises(TypeError):
        fee * 3  # noqa: B018 - the wrapper refuses
    assert unwrap(fee) * 3 == Decimal("0.30")
    assert isinstance(unwrap(fee) * 0.1, Num)
    assert unwrap(fee) * 0.1 == Decimal("0.010")


@pytest.mark.req("ENG-10")
def test_computed_refuses_money_in_two_currencies(tmp_path):
    template = make_docx(tmp_path / "m.docx", ["{{ a_fee }} {{ b_fee }} {{ both }}"])
    compiled = compile_docx(
        template,
        """coquill: 3
fields:
  a_fee: {type: money, currency: SGD}
  b_fee: {type: money, currency: USD}
computed:
  both: {expr: "a_fee + b_fee", type: money}
""",
        tmp=tmp_path,
    )
    job = job_with(
        {
            "a_fee": {"amount": "100.00", "currency": "SGD"},
            "b_fee": {"amount": "100.00", "currency": "USD"},
        }
    )
    with pytest.raises(RenderError) as exc:
        build_context(job, compiled, mode="final")
    assert "both" in exc.value.message and "USD" in exc.value.message
    compiled.computed["both"].type = None  # untyped: still refused
    with pytest.raises(RenderError):
        build_context(job, compiled, mode="final")
