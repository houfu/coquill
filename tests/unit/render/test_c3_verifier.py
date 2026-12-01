"""The independent verifier's cases against the render package (F2, F12,
F13, F15, record), each reproduced through ``render_job`` or the checks."""

from __future__ import annotations

import json

import pytest

from c3_helpers import compile_docx, docx_text, entry, job_with, listing, make_docx
from coquill_engine.errors import IncompleteError
from coquill_engine.render.checks import completeness
from coquill_engine.render.context import build_context, resolve
from coquill_engine.render.renderer import render_job
from coquill_engine.schema.job import ValueState


@pytest.fixture(autouse=True)
def _now(monkeypatch):
    monkeypatch.setenv("COQUILL_NOW", "2026-12-01T09:30:00Z")


def jobdir(tmp_path):
    d = tmp_path / "output" / "job"
    d.mkdir(parents=True)
    (d / "job.job.json").write_text("{}", encoding="utf-8")
    return d


# --- F2: item fields named like dict methods ------------------------------------

ORDERS = [
    "{%p for o in orders %}",
    "{{ loop.index }}. {{ o.name }}: {{ o.items }} worth {{ o.values }}, "
    "{{ o.copy }} copies, {{ o.keys }} keys, {{ o.get }} got"
    "{% if o.update %} (updated){% endif %}",
    "{%p endfor %}",
    "{{ orders|length }} orders: {{ orders|join(', ', attribute='name') }}",
]


def orders_pack(tmp_path):
    template = make_docx(tmp_path / "o.docx", ORDERS)
    return template, compile_docx(template, tmp=tmp_path)


ROW = {
    "name": "N",
    "items": "3 widgets",
    "values": "USD 5",
    "copy": "2",
    "keys": "K",
    "get": "G",
    "update": True,
}


@pytest.mark.req("ENG-3", "D5")
def test_item_fields_named_like_dict_methods_print_their_values(tmp_path):
    template, compiled = orders_pack(tmp_path)
    assert set(compiled.fields["orders"].item_fields) >= {"items", "values", "copy"}
    job = job_with(lists={"orders": [ROW, dict(ROW, name="M", update=False)]})
    d = jobdir(tmp_path)
    text = docx_text(
        d / render_job(job, compiled, template, d, pdf=False).outputs[0].path
    )
    assert "1. N: 3 widgets worth USD 5, 2 copies, K keys, G got (updated)" in text
    assert "2. M: 3 widgets worth USD 5, 2 copies, K keys, G got\n" in text
    assert "2 orders: N, M" in text
    assert "built-in method" not in text


@pytest.mark.req("ENG-3")
@pytest.mark.parametrize("mode", ["gate", "final", "draft"])
def test_items_expose_only_their_fields_in_every_mode(tmp_path, mode):
    from coquill_engine.expr.environment import make_environment

    _, compiled = orders_pack(tmp_path)
    job = job_with(lists={"orders": [{"name": "N", "items": "3 widgets"}]})
    ctx = resolve(job, compiled, mode=mode).context
    item = ctx["orders"][0]
    assert not isinstance(item, dict)
    env = make_environment()
    assert env.from_string("{{ orders[0].items }}").render(ctx) == "3 widgets"
    from jinja2.exceptions import UndefinedError

    for missing in ("pop", "clear", "setdefault", "absent"):
        with pytest.raises(UndefinedError):
            env.from_string("{{ orders[0].%s }}" % missing).render(ctx)


@pytest.mark.req("ENG-3")
def test_item_when_reading_a_method_named_field_is_per_item(tmp_path):
    template = make_docx(
        tmp_path / "w.docx",
        [
            "{%p for o in orders %}",
            "{{ o.name }}{% if o.items == 'many' %}: {{ o.note }}{% endif %}",
            "{%p endfor %}",
        ],
    )
    compiled = compile_docx(template, tmp=tmp_path)
    job = job_with(
        lists={
            "orders": [
                {"name": "A", "items": "many", "note": "big"},
                {"name": "B", "items": "few", "note": "small"},
            ]
        }
    )
    res = resolve(job, compiled, mode="gate")
    assert "orders[2].note" in res.closed and "orders[1].note" not in res.closed


# --- F12a: a skipped value in a template comparison --------------------------------


@pytest.mark.req("ENG-4", "D5")
def test_comparison_with_a_skipped_value_renders_with_the_branch_not_taken(tmp_path):
    template = make_docx(
        tmp_path / "t.docx",
        ["Start {{ a_date }}.{% if a_date > b_date %} Later than B.{% endif %} End."],
    )
    compiled = compile_docx(
        template,
        "coquill: 3\nfields:\n  b_date: {required: false}\n",
        tmp=tmp_path,
    )
    job = job_with(
        {"a_date": "2026-05-01", "b_date": entry(None, state=ValueState.SKIPPED)}
    )
    assert completeness(job, compiled) == []
    d = jobdir(tmp_path)
    text = docx_text(
        d / render_job(job, compiled, template, d, pdf=False).outputs[0].path
    )
    assert "Start 1 May 2026. End." in text


# --- F12b: an optional gate with no entry ----------------------------------------


@pytest.mark.req("ENG-4", "D5")
def test_required_field_behind_an_unanswered_optional_gate_is_a_gap(tmp_path):
    template = make_docx(
        tmp_path / "t.docx",
        ["Hello {{ who }}.{% if not optb %} Value {{ nv }}.{% endif %}"],
    )
    compiled = compile_docx(
        template, "coquill: 3\nfields:\n  optb: {required: false}\n", tmp=tmp_path
    )
    job = job_with({"who": "Ann"})  # no optb entry at all (fill / library path)
    gaps = completeness(job, compiled)
    assert [(g.field, g.reason) for g in gaps] == [("nv", "missing")]
    d = jobdir(tmp_path)
    with pytest.raises(IncompleteError):
        render_job(job, compiled, template, d, pdf=False)
    assert listing(d) == ["job.job.json"]
    job.scalars["nv"] = entry("42")
    text = docx_text(
        d / render_job(job, compiled, template, d, pdf=False).outputs[0].path
    )
    assert "Hello Ann. Value 42." in text


# --- F15: out-of-range stored values -------------------------------------------------


@pytest.mark.req("ENG-4", "ENG-3", "D5")
def test_stored_values_are_validated_against_the_spec_before_rendering(tmp_path):
    template = make_docx(
        tmp_path / "t.docx",
        [
            "Name {{ name }}; method {{ method }}.",
            "{% if pay == 'bank' %}By bank.{% elif pay == 'cheque' %}By cheque."
            "{% endif %}",
            "{%p for m in ms %}",
            "{{ m.title }}",
            "{%p endfor %}",
        ],
    )
    compiled = compile_docx(
        template,
        "coquill: 3\nfields:\n  method:\n    choices:\n      card: {label: Card}\n"
        "      wire: {label: Wire}\n",
        tmp=tmp_path,
    )
    assert compiled.fields["pay"].type.value == "choice"
    job = job_with(
        {"name": "", "method": entry(None), "pay": "cash"},
        lists={"ms": [{"title": "One", "colour": "red"}]},
    )
    gaps = {g.field: g for g in completeness(job, compiled)}
    assert set(gaps) == {"name", "method", "pay", "ms[1].colour"}
    assert all(g.detail.startswith("stored value not usable") for g in gaps.values())
    assert "'cash' is not one of bank, cheque" in gaps["pay"].detail
    d = jobdir(tmp_path)
    with pytest.raises(IncompleteError) as exc:
        render_job(job, compiled, template, d, pdf=False)
    assert {g["field"] for g in exc.value.details["gaps"]} == set(gaps)
    assert listing(d) == ["job.job.json"]


# --- F13: a filtered literal answer is not a leftover tag ------------------------------


@pytest.mark.req("ENG-3")
@pytest.mark.parametrize("flt", ["capitalize", "upper", "lower", "title", "trim"])
def test_a_filtered_answer_with_tag_syntax_is_not_refused(tmp_path, flt):
    template = make_docx(tmp_path / "t.docx", ["Party: {{ n|%s }}." % flt])
    compiled = compile_docx(template, tmp=tmp_path)
    d = jobdir(tmp_path)
    out = render_job(
        job_with({"n": "Smith {{ X }} Ltd"}), compiled, template, d, pdf=False
    )
    text = docx_text(d / out.outputs[0].path)
    assert "{{ x }}" in text.lower()
    assert not any(f.code == "OUT001" for f in out.findings)


# --- record: a value in a closed branch -------------------------------------------------


@pytest.mark.req("GEN-6")
def test_record_marks_a_closed_branch_value_as_not_used(tmp_path):
    from coquill_engine.render.record import write_record

    template = make_docx(
        tmp_path / "t.docx", ["{% if include_bank %}Bank {{ bank_name }}{% endif %}"]
    )
    compiled = compile_docx(template, tmp=tmp_path)
    job = job_with({"include_bank": False, "bank_name": "DBS"})
    write_record(job, compiled, tmp_path)
    rec = json.loads((tmp_path / "record.json").read_text())
    values = {v["path"]: v for v in rec["values"]}
    assert values["bank_name"]["used"] is False and values["include_bank"]["used"]
    md = (tmp_path / "record.md").read_text()
    assert "| bank_name | DBS | DBS | you | set; not used in the document |" in md


@pytest.mark.req("ENG-3")
def test_build_context_still_supports_item_iteration(tmp_path):
    _, compiled = orders_pack(tmp_path)
    ctx = build_context(job_with(lists={"orders": [ROW]}), compiled)
    assert [o.name for o in ctx["orders"]] == ["N"]


# --- second verifier round ------------------------------------------------------


@pytest.mark.req("ENG-4", "D5")
def test_a_required_field_stored_as_skipped_is_a_gap(tmp_path):
    template = make_docx(tmp_path / "t.docx", ["Name: {{ name }}."])
    compiled = compile_docx(template, tmp=tmp_path)
    job = job_with({"name": entry(None, state=ValueState.SKIPPED)})
    gaps = completeness(job, compiled)
    assert [g.field for g in gaps] == ["name"]
    assert "required" in gaps[0].detail
    d = jobdir(tmp_path)
    with pytest.raises(IncompleteError):
        render_job(job, compiled, template, d, pdf=False)
    assert listing(d) == ["job.job.json"]


@pytest.mark.req("ENG-3")
def test_a_comparison_of_incompatible_types_is_a_named_render_error(tmp_path):
    from coquill_engine.errors import RenderError

    template = make_docx(
        tmp_path / "t.docx", ["Fee {{ fee }}.{% if fee > limit %} Over.{% endif %}"]
    )
    compiled = compile_docx(
        template,
        "coquill: 3\nfields:\n  fee: {type: money, currency: SGD}\n"
        "  limit: {type: number}\n",
        tmp=tmp_path,
    )
    job = job_with({"fee": {"amount": "10.00", "currency": "SGD"}, "limit": "5"})
    d = jobdir(tmp_path)
    with pytest.raises(RenderError) as exc:
        render_job(job, compiled, template, d, pdf=False)
    msg = exc.value.message
    assert "fee (money)" in msg and "limit (number)" in msg
    assert "not supported between" not in msg and "TypeError" not in msg
    assert exc.value.details["types"] == {"fee": "money", "limit": "number"}
    assert listing(d) == ["job.job.json"]


# --- code review: computed gates (RV3) -----------------------------------------

GATE_OV = (
    "coquill: 3\nfields:\n  fee: {type: number}\n  qty: {type: number}\n"
    '  approver: {required: true}\ncomputed:\n  total: "fee * qty"\n'
)
GATE_BODY = [
    "Fee {{ fee }} qty {{ qty }}.",
    "{%p if total > 100 %}",
    "Large order approved by {{ approver }}.",
    "{%p endif %}",
    "End.",
]


@pytest.mark.req("ENG-3", "ENG-10")
def test_a_field_behind_a_computed_gate_is_reachable_once_the_inputs_are_known(
    tmp_path,
):
    template = make_docx(tmp_path / "g.docx", GATE_BODY)
    compiled = compile_docx(template, GATE_OV, tmp=tmp_path)
    assert "approver" in compiled.fields and "total" in compiled.computed
    # inputs unanswered: the computed value is unknown, so is the gate
    assert (
        resolve(job_with({"fee": "50"}), compiled, mode="gate").reach["approver"]
        == "unknown"
    )
    job = job_with({"fee": "50", "qty": "5"})
    assert resolve(job, compiled, mode="gate").reach["approver"] == "true"
    assert [(g.field, g.reason) for g in completeness(job, compiled)] == [
        ("approver", "missing")
    ]
    job.scalars["approver"] = entry("Bob Lim")
    d = jobdir(tmp_path)
    text = docx_text(
        d / render_job(job, compiled, template, d, pdf=False).outputs[0].path
    )
    assert "Large order approved by Bob Lim." in text


@pytest.mark.req("ENG-3", "ENG-10")
def test_a_small_order_closes_the_computed_gate_and_renders(tmp_path):
    template = make_docx(tmp_path / "g.docx", GATE_BODY)
    compiled = compile_docx(template, GATE_OV, tmp=tmp_path)
    job = job_with({"fee": "1", "qty": "1"})
    res = resolve(job, compiled, mode="gate")
    assert res.reach["approver"] == "false" and "approver" in res.closed
    assert completeness(job, compiled) == []
    d = jobdir(tmp_path)
    text = docx_text(
        d / render_job(job, compiled, template, d, pdf=False).outputs[0].path
    )
    assert "Large order" not in text and "End." in text


@pytest.mark.req("ENG-10")
def test_a_computed_gate_reading_a_pending_value_stays_unknown(tmp_path):
    template = make_docx(tmp_path / "g.docx", GATE_BODY)
    compiled = compile_docx(template, GATE_OV, tmp=tmp_path)
    job = job_with({"fee": "50", "qty": entry(None, state=ValueState.PENDING)})
    assert resolve(job, compiled, mode="gate").reach["approver"] == "unknown"
    draft = build_context(job, compiled, mode="draft")
    from coquill_engine.values.display import PendingValue

    assert isinstance(draft["total"], PendingValue)


# --- inputs to a computed gate (DESIGN §23, RB10) -------------------------------


@pytest.mark.req("ENG-4", "ENG-10")
def test_a_pending_input_of_a_computed_gate_is_a_pending_gate_on_a_draft(tmp_path):
    from coquill_engine.render.checks import tested_names

    template = make_docx(tmp_path / "g.docx", GATE_BODY)
    ov = GATE_OV + '  big: "total * 2"\n'
    compiled = compile_docx(template, ov, tmp=tmp_path)
    assert {"total", "fee", "qty"} <= tested_names(compiled)
    job = job_with({"fee": "50", "qty": entry(None, state=ValueState.PENDING)})
    gaps = completeness(job, compiled, draft=True)
    assert [(g.field, g.reason) for g in gaps] == [("qty", "pending_gate")]
    d = jobdir(tmp_path)
    with pytest.raises(IncompleteError):
        render_job(job, compiled, template, d, pdf=False, draft=True)
    assert listing(d) == ["job.job.json"]


@pytest.mark.req("ENG-4", "ENG-10")
def test_a_pending_value_read_only_by_a_printed_computed_value_still_drafts(tmp_path):
    from coquill_engine.render.checks import tested_names

    template = make_docx(
        tmp_path / "p.docx", ["Fee {{ fee }} qty {{ qty }} total {{ total }}."]
    )
    compiled = compile_docx(
        template,
        "coquill: 3\nfields:\n  fee: {type: number}\n  qty: {type: number}\n"
        'computed:\n  total: "fee * qty"\n',
        tmp=tmp_path,
    )
    assert not {"fee", "qty"} & tested_names(compiled)
    job = job_with({"fee": "50", "qty": entry(None, state=ValueState.PENDING)})
    assert completeness(job, compiled, draft=True) == []
    d = jobdir(tmp_path)
    out = render_job(job, compiled, template, d, pdf=False, draft=True)
    assert "total [PENDING: total]" in docx_text(d / out.outputs[0].path)
