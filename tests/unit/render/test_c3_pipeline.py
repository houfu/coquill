"""The finish pipeline around the render: refusals list every gap (ENG-4),
escalations (ENG-2), draft renders, naming (GEN-9), review copy (GEN-13),
scrub (ENG-18), PDF handoff (ENG-14), computed values printed (ENG-10)."""

from __future__ import annotations

import zipfile

import pytest

from c3_helpers import (
    compile_docx,
    docx_text,
    entry,
    job_with,
    listing,
    make_docx,
    part_xml,
    spike1,
)
from coquill_engine.errors import IncompleteError
from coquill_engine.render import renderer
from coquill_engine.render.renderer import output_stem, render_job
from coquill_engine.schema.common import Severity
from coquill_engine.schema.job import RuleAck, Signoff, ValueState


@pytest.fixture(autouse=True)
def _now(monkeypatch):
    monkeypatch.setenv("COQUILL_NOW", "2026-12-01T09:30:00Z")


def jobdir(tmp_path, name="job"):
    d = tmp_path / "output" / name
    d.mkdir(parents=True)
    (d / f"{name}.job.json").write_text("{}", encoding="utf-8")
    return d


# --- ENG-4: refusal lists every gap; nothing written ---------------------------


@pytest.mark.req("ENG-4", "GEN-4")
def test_refusal_carries_every_gap_and_writes_nothing(tmp_path):
    template, compiled, job = spike1(
        tmp_path, client_email=None, consultant_name=None, bank_name=None
    )
    job.scalars["payment_terms"] = entry(None, state=ValueState.PENDING)
    job.scalars["governing_law"] = entry(
        "Singapore", state=ValueState.NEEDS_CONFIRM, reason="suggested"
    )
    d = jobdir(tmp_path)
    before = listing(d)
    with pytest.raises(IncompleteError) as exc:
        render_job(job, compiled, template, d, pdf=True, review_copy=True)
    gaps = {(g["field"], g["reason"]) for g in exc.value.details["gaps"]}
    assert gaps == {
        ("client_email", "missing"),
        ("consultant_name", "missing"),
        ("bank_name", "missing"),
        ("payment_terms", "pending"),
        ("governing_law", "confirm"),
    }
    assert exc.value.exit_code == 3
    assert listing(d) == before


RULES = """coquill: 3
fields:
  fee: {type: money, currency: SGD}
rules:
  - id: fee_positive
    check: fee > 0
    message: "The fee must be more than zero."
  - id: fee_round
    check: fee >= 1000
    message: "A small fee; check it."
    severity: warning
  - id: fee_cap
    check: fee <= 100000
    message: "Fees over SGD 100,000 need partner approval."
    severity: escalate
"""


def fee_pack(tmp_path):
    template = make_docx(tmp_path / "t.docx", ["Fee: {{ fee }}"])
    return template, compile_docx(template, RULES, tmp=tmp_path)


def fee_job(amount):
    return job_with({"fee": {"amount": amount, "currency": "SGD"}})


@pytest.mark.req("ENG-4", "ENG-2")
def test_error_rule_blocks_and_warning_rule_is_returned(tmp_path):
    template, compiled = fee_pack(tmp_path)
    d = jobdir(tmp_path)
    with pytest.raises(IncompleteError) as exc:
        render_job(fee_job("0.00"), compiled, template, d, pdf=False)
    assert [(g["field"], g["reason"]) for g in exc.value.details["gaps"]] == [
        ("fee_positive", "rule")
    ]
    assert listing(d) == ["job.job.json"]
    out = render_job(fee_job("500.00"), compiled, template, d, pdf=False)
    warn = [f for f in out.findings if f.code == "RUL001"]
    assert [(f.subject, f.severity) for f in warn] == [("fee_round", Severity.WARNING)]


@pytest.mark.req("ENG-2")
def test_escalate_rule_blocks_until_acknowledged_then_renders(tmp_path):
    template, compiled = fee_pack(tmp_path)
    d = jobdir(tmp_path)
    job = fee_job("250000.00")
    for draft in (False, True):
        with pytest.raises(IncompleteError) as exc:
            render_job(job, compiled, template, d, pdf=False, draft=draft)
        assert [(g["field"], g["reason"]) for g in exc.value.details["gaps"]] == [
            ("fee_cap", "ack")
        ]
    assert listing(d) == ["job.job.json"]
    job.acks.append(RuleAck(rule_id="fee_cap", at="2026-12-01T09:00:00Z", turn=2))
    out = render_job(job, compiled, template, d, pdf=False)
    assert "Fee: SGD 250,000.00" in docx_text(d / out.outputs[0].path)
    esc = [f for f in out.findings if f.code == "RUL001"]
    assert esc[0].subject == "fee_cap" and esc[0].data["acknowledged"] is True


# --- draft renders --------------------------------------------------------------


@pytest.mark.req("ENG-3", "D5", "GEN-9")
def test_draft_render_prints_pending_markers_and_never_a_blank(tmp_path):
    template, compiled, job = spike1(tmp_path, client_email=None, bank_name=None)
    job.scalars["payment_terms"] = entry(None, state=ValueState.PENDING)
    d = jobdir(tmp_path)
    out = render_job(job, compiled, template, d, pdf=False, draft=True)
    kinds = {o.kind: o for o in out.outputs}
    assert kinds["docx"].path == "consulting_agreement_2026-12-01_01_DRAFT.docx"
    assert all(o.draft for o in out.outputs)
    text = docx_text(d / kinds["docx"].path)
    assert "Email: [PENDING: Client email]" in text
    assert "Bank Name: [PENDING: Bank name]" in text
    assert "[PENDING: Payment terms]" in text
    assert "Email: \n" not in text
    assert (d / kinds["txt"].path).read_text(encoding="utf-8") == text
    assert not [f for f in out.findings if f.severity is Severity.ERROR]


@pytest.mark.req("ENG-4", "GEN-9")
def test_draft_render_with_a_pending_gate_is_refused(tmp_path):
    template, compiled, job = spike1(tmp_path)
    job.scalars["include_ip_clause"] = entry(None, state=ValueState.PENDING)
    d = jobdir(tmp_path)
    with pytest.raises(IncompleteError) as exc:
        render_job(job, compiled, template, d, pdf=False, draft=True)
    assert [(g["field"], g["reason"]) for g in exc.value.details["gaps"]] == [
        ("include_ip_clause", "pending_gate")
    ]
    assert listing(d) == ["job.job.json"]


@pytest.mark.req("ENG-3", "D5", "GEN-4")
def test_may_stay_pending_has_no_effect_a_final_render_is_refused(tmp_path):
    """DESIGN §21 (RV5): a pending value refuses a final render whatever the
    overlay says; a draft render prints the marker and reports the field."""
    template = make_docx(
        tmp_path / "t.docx", ["Client {{ client_name }}; ref {{ ref }}"]
    )
    compiled = compile_docx(
        template, "coquill: 3\nfields:\n  ref: {may_stay_pending: true}\n", tmp=tmp_path
    )
    job = job_with(
        {"client_name": "Acme", "ref": entry(None, state=ValueState.PENDING)}
    )
    d = jobdir(tmp_path)
    with pytest.raises(IncompleteError) as exc:
        render_job(job, compiled, template, d, pdf=False)
    assert [(g["field"], g["reason"]) for g in exc.value.details["gaps"]] == [
        ("ref", "pending")
    ]
    assert listing(d) == ["job.job.json"]
    out = render_job(job, compiled, template, d, pdf=False, draft=True)
    assert "ref [PENDING: Ref]" in docx_text(d / out.outputs[0].path)
    assert out.pending == ["ref"]


@pytest.mark.req("ENG-3", "D5")
def test_a_complete_final_render_reports_no_pending_markers(tmp_path):
    template, compiled, job = spike1(tmp_path)
    d = jobdir(tmp_path)
    assert render_job(job, compiled, template, d, pdf=False).pending == []
    out = render_job(job, compiled, template, d, pdf=False, draft=True)
    assert out.pending == []  # a draft render of a complete job prints none


# --- naming (GEN-9) ---------------------------------------------------------------


NAMING = 'coquill: 3\nnaming: "nda_{{ client_name|slug }}_{{ start_date|iso }}"\n'


def naming_pack(tmp_path, overlay=NAMING):
    template = make_docx(tmp_path / "t.docx", ["{{ client_name }} {{ start_date }}"])
    return template, compile_docx(template, overlay, tmp=tmp_path)


@pytest.mark.req("GEN-9")
def test_output_stem_naming_version_and_draft(tmp_path):
    template, compiled = naming_pack(tmp_path)
    job = job_with({"client_name": "Smith & Sons", "start_date": "2026-12-05"})
    assert output_stem(job, compiled) == "nda_smith-sons_2026-12-05"
    job.version = 2
    assert output_stem(job, compiled) == "nda_smith-sons_2026-12-05_v2"
    job.review_required = True
    assert output_stem(job, compiled) == "nda_smith-sons_2026-12-05_v2_DRAFT"
    job.signoff = Signoff(
        by="A. Reviewer", at="2026-12-02T00:00:00Z", output_sha256="x", output_path="y"
    )
    assert output_stem(job, compiled) == "nda_smith-sons_2026-12-05_v2"


@pytest.mark.req("GEN-9")
def test_output_stem_falls_back_to_the_job_id(tmp_path):
    template, compiled = naming_pack(tmp_path)
    job = job_with({"client_name": entry(None, state=ValueState.PENDING)})
    assert output_stem(job, compiled) == job.job_id
    other = tmp_path / "plain"
    other.mkdir()
    template, plain = naming_pack(other, overlay=None)
    assert output_stem(job_with({}), plain) == "test_2026-12-01_01"


@pytest.mark.req("GEN-9")
def test_naming_cannot_leave_the_job_folder(tmp_path):
    template, compiled = naming_pack(
        tmp_path, 'coquill: 3\nnaming: "../{{ client_name }}/x"\n'
    )
    job = job_with({"client_name": "a/../../b <c> & d", "start_date": "2026-12-05"})
    stem = output_stem(job, compiled)
    assert "/" not in stem and "\\" not in stem and not stem.startswith(".")
    assert "&amp;" not in stem


@pytest.mark.req("GEN-9")
def test_review_required_pack_renders_draft_named_outputs_once(tmp_path):
    template, compiled, job = spike1(tmp_path)
    job.review_required = True
    d = jobdir(tmp_path)
    out = render_job(job, compiled, template, d, pdf=False, draft=True)
    assert out.outputs[0].path == "consulting_agreement_2026-12-01_01_DRAFT.docx"
    out = render_job(job, compiled, template, d, pdf=False)
    assert out.outputs[0].draft is True
    job.review_required = False
    out = render_job(job, compiled, template, d, pdf=False)
    assert out.outputs[0].path == "consulting_agreement_2026-12-01_01.docx"
    assert out.outputs[0].draft is False


# --- review copy (GEN-13) -----------------------------------------------------------


@pytest.mark.req("GEN-13")
def test_review_copy_highlights_values_and_leaves_the_real_output_identical(tmp_path):
    template, compiled, job = spike1(tmp_path)
    plain_dir = jobdir(tmp_path, "plain")
    plain = render_job(job, compiled, template, plain_dir, pdf=False)
    both_dir = jobdir(tmp_path, "both")
    both = render_job(job, compiled, template, both_dir, pdf=False, review_copy=True)
    a = {o.kind: o for o in plain.outputs}
    b = {o.kind: o for o in both.outputs}
    assert set(b) == {"docx", "txt", "review_docx"}
    assert b["review_docx"].path == "consulting_agreement_2026-12-01_01.review.docx"
    assert (plain_dir / a["docx"].path).read_bytes() == (
        both_dir / b["docx"].path
    ).read_bytes()
    assert a["docx"].sha256 == b["docx"].sha256
    review = both_dir / b["review_docx"].path
    body = part_xml(review, "word/document.xml").decode("utf-8")
    assert body.count("<w:highlight ") >= 20
    assert "" not in body and "" not in body
    assert docx_text(review) == docx_text(both_dir / b["docx"].path)
    real = part_xml(both_dir / b["docx"].path, "word/document.xml").decode("utf-8")
    assert "<w:highlight " not in real


# --- scrub (ENG-18) ------------------------------------------------------------------


def core(path):
    return part_xml(path, "docProps/core.xml").decode("utf-8")


@pytest.mark.req("ENG-18")
def test_every_output_is_scrubbed_and_verified(tmp_path):
    template, compiled, job = spike1(tmp_path)
    assert "python-docx" in core(template)  # the template's author metadata
    d = jobdir(tmp_path)
    out = render_job(job, compiled, template, d, pdf=False, review_copy=True)
    for o in out.outputs:
        if o.kind.endswith("docx"):
            assert "python-docx" not in core(d / o.path), o.path
    assert not [f for f in out.findings if f.code == "OUT010"]


@pytest.mark.req("ENG-18")
def test_metadata_left_after_the_scrub_refuses_the_render(tmp_path, monkeypatch):
    """DESIGN §21: OUT010 is a render failure (exit 11), no output kept."""
    from coquill_engine.errors import OutputCheckFailed
    from coquill_engine.word import scrub as word_scrub

    def no_scrub(docx, out, **kw):
        out.write_bytes(docx.read_bytes())
        return word_scrub.ScrubResult()

    monkeypatch.setattr(word_scrub, "scrub", no_scrub)
    template, compiled, job = spike1(tmp_path)
    d = jobdir(tmp_path)
    with pytest.raises(OutputCheckFailed) as exc:
        render_job(job, compiled, template, d, pdf=False)
    assert exc.value.exit_code == 11
    assert any("python-docx" in f["message"] for f in exc.value.details["findings"])
    assert listing(d) == ["job.job.json"]


@pytest.mark.req("ENG-18")
def test_what_the_scrub_reports_or_refuses_reaches_the_findings(tmp_path, monkeypatch):
    from coquill_engine.word import scrub as word_scrub

    real = word_scrub.scrub

    def reporting(docx, out, **kw):
        result = real(docx, out, **kw)
        result.reported["hidden-text"] = "secret clause"
        result.reported["hyperlink-targets"] = "https://client.example/matter"
        result.refused.append("https://dms.example/template.dotm")
        return result

    monkeypatch.setattr(word_scrub, "scrub", reporting)
    template, compiled, job = spike1(tmp_path)
    d = jobdir(tmp_path)
    out = render_job(job, compiled, template, d, pdf=False)
    by = {(f.code, f.subject): f for f in out.findings}
    assert "secret clause" in by[("DOC021", "hidden-text")].message
    assert ("DOC021", "hyperlink-targets") in by
    assert ("DOC016", "https://dms.example/template.dotm") in by
    assert out.outputs  # reported items do not refuse the render


@pytest.mark.req("ENG-18")
def test_a_clean_scrub_adds_no_report_findings(tmp_path):
    template, compiled, job = spike1(tmp_path)
    out = render_job(job, compiled, template, jobdir(tmp_path), pdf=False)
    assert not [f for f in out.findings if f.code in ("DOC016", "OUT010")]


# --- post-render checks get what they need ---------------------------------------------


@pytest.mark.req("ENG-4", "ENG-17")
def test_output_checks_receive_section_count_and_literal_answers(tmp_path, monkeypatch):
    from coquill_engine.word import structure

    seen = {}
    real = structure.check_output

    def spy(docx, **kw):
        seen.update(kw)
        return real(docx, **kw)

    monkeypatch.setattr(structure, "check_output", spy)
    template, compiled, job = spike1(tmp_path, client_name="Acme {{ 7*7 }} Ltd")
    out = render_job(job, compiled, template, jobdir(tmp_path), pdf=False)
    assert seen["expected_sections"] == structure.count_sections(template) == 1
    assert "Acme {{ 7*7 }} Ltd" in seen["literal_values"]
    assert not [f for f in out.findings if f.code == "OUT001"]
    assert any(f.code == "OUT002" for f in out.findings)  # residue is a warning


# --- PDF (ENG-14) ----------------------------------------------------------------------


@pytest.mark.req("ENG-14")
def test_pdf_failure_is_a_handoff_not_an_error(tmp_path, monkeypatch):
    from coquill_engine.word import pdf as word_pdf

    monkeypatch.setattr(word_pdf, "find_soffice", lambda: None)
    template, compiled, job = spike1(tmp_path)
    d = jobdir(tmp_path)
    out = render_job(job, compiled, template, d, pdf=True)
    assert [h.step for h in out.handoffs] == ["pdf"]
    assert out.handoffs[0].path == str(d / "consulting_agreement_2026-12-01_01.docx")
    assert "LibreOffice" in out.handoffs[0].reason
    assert {o.kind for o in out.outputs} == {"docx", "txt"}


# --- computed values printed (ENG-10) --------------------------------------------------


@pytest.mark.req("ENG-10")
def test_computed_values_print_in_the_document(tmp_path):
    template = make_docx(
        tmp_path / "t.docx",
        [
            "Fee {{ fee }} plus GST {{ gst }} makes {{ total }}; {{ count }} items.",
            "{%p for it in items %}",
            "{{ it.name }}",
            "{%p endfor %}",
        ],
    )
    compiled = compile_docx(
        template,
        """coquill: 3
fields:
  fee: {type: money, currency: SGD}
computed:
  gst: {expr: "fee * 0.09", type: money}
  total: {expr: "fee + gst", type: money}
  count: "items|length"
""",
        tmp=tmp_path,
    )
    assert list(compiled.computed) == ["gst", "total", "count"]
    assert not {"gst", "total", "count"} & set(compiled.fields)
    job = job_with(
        {"fee": {"amount": "1000.00", "currency": "SGD"}},
        {"items": [{"name": "a"}, {"name": "b"}]},
    )
    d = jobdir(tmp_path)
    out = render_job(job, compiled, template, d, pdf=False)
    text = docx_text(d / out.outputs[0].path)
    assert "Fee SGD 1,000.00 plus GST SGD 90.00 makes SGD 1,090.00; 2 items." in text


@pytest.mark.req("ENG-3", "D5")
def test_draft_render_of_a_list_with_no_items_prints_a_pending_item(tmp_path):
    template, compiled, job = spike1(tmp_path)
    del job.lists["milestones"]
    d = jobdir(tmp_path)
    out = render_job(job, compiled, template, d, pdf=False, draft=True)
    text = docx_text(d / out.outputs[0].path)
    assert "[PENDING: Title (Milestones 1)]" in text
    with pytest.raises(IncompleteError) as exc:
        render_job(job, compiled, template, d, pdf=False)
    assert ("milestones", "missing") in [
        (g["field"], g["reason"]) for g in exc.value.details["gaps"]
    ]
