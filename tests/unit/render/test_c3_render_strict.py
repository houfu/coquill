"""ENG-3 end to end through ``render_job``: escaping (D4), strict values (D5),
types from the schema (D6), parts rendered once, answers rendered literally,
control characters normalised by type. Outputs are read back with
``word.text.docx_to_text`` (or zipfile + ElementTree)."""

from __future__ import annotations

import pytest

from c3_helpers import (
    CC,
    CE,
    W,
    compile_docx,
    docx_text,
    entry,
    job_with,
    listing,
    make_docx,
    paragraphs,
    part_xml,
    spike1,
)
from coquill_engine.errors import IncompleteError, RenderError, SandboxViolation
from coquill_engine.render.renderer import render_job
from coquill_engine.schema._base import to_jsonable


@pytest.fixture(autouse=True)
def _now(monkeypatch):
    monkeypatch.setenv("COQUILL_NOW", "2026-12-01T09:30:00Z")


def jobdir(tmp_path):
    d = tmp_path / "output" / "job"
    d.mkdir(parents=True)
    (d / "job.job.json").write_text("{}", encoding="utf-8")
    return d


def render(job, compiled, template, d, **kw):
    kw.setdefault("pdf", False)
    return render_job(job, compiled, template, d, **kw)


# --- D4: escaping ---------------------------------------------------------------


@pytest.mark.req("ENG-3", "D4")
def test_ampersand_and_angle_brackets_render_intact_in_body_and_footer(tmp_path):
    # p3_src prints {{ a }} in the body and in the footer
    template = CC / "p3_src.docx"
    compiled = compile_docx(template, tmp=tmp_path)
    value = "Smith & Sons <UK> Ltd"
    job = job_with({"a": value})
    d = jobdir(tmp_path)
    out = render(job, compiled, template, d)
    docx = d / out.outputs[0].path
    text = docx_text(docx)
    assert text.count(value) == 2, text
    footers = [
        n for n in __import__("zipfile").ZipFile(docx).namelist() if "footer" in n
    ]
    assert any(value in "".join(paragraphs(docx, f)) for f in footers)
    assert b"Smith &amp; Sons &lt;UK&gt; Ltd" in part_xml(docx, "word/document.xml")


@pytest.mark.req("ENG-3", "D4")
def test_spike1_with_ampersand_in_client_name_round_trips(tmp_path):
    template, compiled, job = spike1(tmp_path, client_name="Smith & Sons <UK> Ltd")
    d = jobdir(tmp_path)
    out = render(job, compiled, template, d)
    assert "Name: Smith & Sons <UK> Ltd" in docx_text(d / out.outputs[0].path)


# --- D5: missing values ---------------------------------------------------------


@pytest.mark.req("ENG-3", "ENG-4", "D5")
def test_missing_required_value_stops_render_and_writes_nothing(tmp_path):
    template, compiled, job = spike1(tmp_path, client_email=None)
    d = jobdir(tmp_path)
    before = listing(d)
    with pytest.raises(IncompleteError) as exc:
        render(job, compiled, template, d, review_copy=True)
    gaps = exc.value.details["gaps"]
    assert {"field": "client_email", "reason": "missing", "detail": "Client email"} in [
        dict(g) for g in gaps
    ]
    assert listing(d) == before


@pytest.mark.req("ENG-3", "D5")
def test_undefined_name_at_render_is_an_error_not_a_blank(tmp_path):
    # A compiled template that has lost a field (stale cache, say): the
    # completeness check cannot see it, StrictUndefined still stops the render.
    template = make_docx(tmp_path / "t.docx", ["Client: {{ client_name }}"])
    compiled = compile_docx(template, tmp=tmp_path)
    del compiled.fields["client_name"]
    compiled.order.remove("client_name")
    d = jobdir(tmp_path)
    before = listing(d)
    with pytest.raises(RenderError) as exc:
        render(job_with({}), compiled, template, d)
    assert "client_name" in exc.value.message
    assert listing(d) == before


# --- D6: types from the schema ----------------------------------------------------


@pytest.mark.req("ENG-3", "D6")
def test_text_answer_no_stays_text_and_a_boolean_chooses_its_branch(tmp_path):
    template = make_docx(
        tmp_path / "t.docx",
        [
            "Country: {{ country }}",
            "Status: {% if is_resident %}resident{% else %}non-resident{% endif %}",
            "Code: {{ code }}",
        ],
    )
    compiled = compile_docx(template, tmp=tmp_path)
    assert compiled.fields["country"].type.value == "text"
    assert compiled.fields["is_resident"].type.value == "boolean"
    from c3_helpers import parsed

    job = job_with(
        {
            name: parsed(compiled.fields[name], text)
            for name, text in (
                ("country", "No"),
                ("is_resident", "no"),
                ("code", "012"),
            )
        }
    )
    d = jobdir(tmp_path)
    text = docx_text(d / render(job, compiled, template, d).outputs[0].path)
    assert "Country: No" in text
    assert "Status: non-resident" in text
    assert "Code: 012" in text


# --- every part once; tag syntax in an answer is literal --------------------------


PAYLOADS = [
    ("p1_src_1.docx", "Acme {{ 7*7 }} Ltd"),
    ("p1_src_2.docx", "Acme {{ 7*7 }} Ltd"),
    ("p1b_src.docx", "Acme {{ cycler.__init__.__globals__.os.getcwd() }} Ltd"),
    ("p11_src.docx", "Ref Acme {{ 7*7 }} Ltd"),
    ("p1_src_2.docx", "Acme {% if true %}X{% endif %} {# c #} Ltd"),
]


@pytest.mark.req("ENG-3")
@pytest.mark.parametrize("name, payload", PAYLOADS)
def test_tag_syntax_in_an_answer_renders_literally_everywhere(tmp_path, name, payload):
    """Report 13 item 1: in a two-section document docxtpl rendered the
    footnotes once per section, so the answer itself became a template
    (``Acme 49 Ltd``). Every part renders exactly once; the answer stays
    literal in body, footnote and footer, and OUT001 does not fire on it."""
    template = CE / name
    compiled = compile_docx(template, tmp=tmp_path)
    d = jobdir(tmp_path)
    out = render(job_with({"party": payload}), compiled, template, d)
    text = docx_text(d / out.outputs[0].path)
    assert payload in text
    assert "Acme 49 Ltd" not in text
    assert not any(f.code == "OUT001" for f in out.findings)
    import os

    assert os.getcwd() not in text


@pytest.mark.req("ENG-3")
def test_payload_in_footnote_appears_once_per_reference(tmp_path):
    template = CE / "p1_src_2.docx"
    compiled = compile_docx(template, tmp=tmp_path)
    d = jobdir(tmp_path)
    out = render(job_with({"party": "Acme {{ 7*7 }} Ltd"}), compiled, template, d)
    notes = paragraphs(d / out.outputs[0].path, "word/footnotes.xml")
    assert any("Acme {{ 7*7 }} Ltd" in p for p in notes)
    assert not any("49" in p for p in notes)


@pytest.mark.req("ENG-3")
def test_template_side_code_execution_is_refused_by_the_sandbox(tmp_path):
    template = CE / "p2_src.docx"
    compiled = compile_docx(template, tmp=tmp_path)
    assert any(f.code == "TPL018" for f in compiled.findings)
    d = jobdir(tmp_path)
    before = listing(d)
    with pytest.raises(SandboxViolation):
        render(job_with({}), compiled, template, d)
    assert listing(d) == before


@pytest.mark.req("ENG-3")
def test_sandbox_renders_an_ordinary_template_normally(tmp_path):
    template = CE / "p2b_src.docx"
    compiled = compile_docx(template, tmp=tmp_path)
    job = job_with(lists={"items": [{"name": "A&B"}, {"name": "C"}]})
    d = jobdir(tmp_path)
    text = docx_text(d / render(job, compiled, template, d).outputs[0].path)
    assert "A&B" in text and "C" in text


@pytest.mark.req("ENG-3")
def test_a_leftover_tag_in_the_output_refuses_the_render(tmp_path):
    template = make_docx(tmp_path / "t.docx", ["A {{ '{{ x }}' }} B"])
    compiled = compile_docx(template, tmp=tmp_path)
    d = jobdir(tmp_path)
    before = listing(d)
    from coquill_engine.errors import OutputCheckFailed

    with pytest.raises(OutputCheckFailed) as exc:
        render(job_with({}), compiled, template, d)
    assert exc.value.details["findings"][0]["code"] == "OUT001"
    assert listing(d) == before


# --- control characters (report 13 item 2) ---------------------------------------

# Each character of report 13's table, stored RAW in the job (an edited or
# imported job file: no parser ran), rendered in body and footer (p3_src).
CONTROL = [
    ("\a", "Acme Ltd"),  # BEL split the paragraph: removed
    ("\f", "Acme Ltd"),  # form feed made a page break: removed
    ("\t", "Acme Ltd"),  # single-line text: a space
    ("\n", "Acme Ltd"),  # single-line text: a space
    ("\x0b", "Acme Ltd"),  # vertical tab crashed the footer: a space
    ("\r", "Acme Ltd"),
    ("\r\n", "Acme Ltd"),
    ("\x1b", "Acme Ltd"),
    ("\x85", "Acme Ltd"),
]


@pytest.mark.req("ENG-3", "ENG-6")
@pytest.mark.parametrize("char, shown", CONTROL, ids=[repr(c) for c, _ in CONTROL])
def test_control_character_in_text_answer_is_normalised_at_render(
    tmp_path, char, shown
):
    template = CC / "p3_src.docx"
    compiled = compile_docx(template, tmp=tmp_path)
    plain = render(job_with({"a": "Acme Ltd"}), compiled, template, jobdir(tmp_path))
    plain_doc = tmp_path / "output" / "job" / plain.outputs[0].path
    expected = paragraphs(plain_doc)

    d = tmp_path / "second"
    d.mkdir()
    out = render(job_with({"a": f"Acme {char}Ltd"}), compiled, template, d)
    docx = d / out.outputs[0].path
    got = paragraphs(docx)
    shown_text = [p.replace("Acme  Ltd", "Acme Ltd") for p in got]
    assert len(got) == len(expected)  # no split paragraphs
    assert shown_text == expected
    body = part_xml(docx, "word/document.xml")
    assert b"<w:br" not in body and b"<w:tab/>" not in body.split(b"<w:body>")[1]
    for ch in "\a\f\x0b\r\x1b":
        assert ch.encode() not in body


@pytest.mark.req("ENG-3", "ENG-6")
def test_control_characters_in_text_block_keep_lines_and_tabs_only(tmp_path):
    template = CC / "p3_src.docx"
    compiled = compile_docx(
        template, "coquill: 3\nfields:\n  a: {type: text_block}\n", tmp=tmp_path
    )
    d = jobdir(tmp_path)
    out = render(
        job_with({"a": "Line1\x0bLine2\r\nLine3\tTabbed\a\fEnd"}), compiled, template, d
    )
    docx = d / out.outputs[0].path
    body = part_xml(docx, "word/document.xml").decode("utf-8")
    assert body.count("<w:br/>") >= 2  # \x0b and CRLF became line breaks
    assert "<w:tab/>" in body
    text = docx_text(docx)
    assert "TabbedEnd" in text  # BEL and form feed removed, no page break
    assert 'w:type="page"' not in body


@pytest.mark.req("ENG-3", "ENG-6")
def test_nul_in_a_stored_value_refuses_instead_of_printing(tmp_path):
    template = CC / "p3_src.docx"
    compiled = compile_docx(template, tmp=tmp_path)
    d = jobdir(tmp_path)
    before = listing(d)
    with pytest.raises(RenderError):
        render(job_with({"a": "Acme\x00Ltd"}), compiled, template, d)
    assert listing(d) == before


# --- the job is not mutated ---------------------------------------------------------


@pytest.mark.req("ENG-3", "GEN-6")
def test_render_job_does_not_mutate_the_job(tmp_path):
    template, compiled, job = spike1(tmp_path)
    before = to_jsonable(job)
    render(job, compiled, template, jobdir(tmp_path), review_copy=True)
    assert to_jsonable(job) == before
    assert job.outputs == [] and job.events == []


@pytest.mark.req("ENG-3", "D6")
def test_a_non_text_value_stored_for_a_text_field_is_refused(tmp_path):
    template = make_docx(tmp_path / "t.docx", ["Country: {{ country }}"])
    compiled = compile_docx(template, tmp=tmp_path)
    d = jobdir(tmp_path)
    with pytest.raises(RenderError) as exc:
        render(job_with({"country": False}), compiled, template, d)
    assert "country" in exc.value.message
