"""AUT-5 tag insertion from an accepted plan (authoring.tagger), AUT-9 (the
base is never written), hard rule 1 (tags only)."""

from __future__ import annotations

import hashlib
import json
import shutil
import zipfile
from pathlib import Path

import pytest

from coquill_engine.authoring import invariant, tagger
from coquill_engine.errors import TagRefused
from coquill_engine.schema._base import from_jsonable
from coquill_engine.schema.authoring import PlanEntry, TagPlan
from coquill_engine.word import ox

CORPUS = Path(__file__).resolve().parents[1] / "corpus"
S2 = CORPUS / "spike2"
P1 = S2 / "precedents" / "p1_helios_grid_baker_finch_signed_2026-04.docx"
P2 = S2 / "precedents" / "p2_northlake_calder_signed_2026-09.docx"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


@pytest.fixture(autouse=True)
def _now(monkeypatch):
    monkeypatch.setenv("COQUILL_NOW", "2026-12-01T09:00:00Z")


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def v4_plan() -> TagPlan:
    return from_jsonable(
        TagPlan, json.loads((S2 / "plan/tag_plan.v4.json").read_text())
    )


def spike_entry(e: dict, policy: str = "uniform", row: str = "R1") -> PlanEntry:
    return PlanEntry(
        row_id=e.get("diff_id", row),
        op="wrap_variable",
        paragraph_id="src1/body/%04d" % e["location"]["idx"],
        span=[e["start"], e["end"]],
        literal=e["literal"],
        tag=e["tag"],
        expected_paragraph_text=e["expected_paragraph_text"],
        format_policy=policy,
    )


def copy_base(tmp_path: Path, src: Path = P1) -> Path:
    dst = tmp_path / "base.docx"
    shutil.copy(src, dst)
    return dst


def text_of(path: Path, index: int) -> str:
    root = ox.open_package(path).xml("word/document.xml")
    return tagger.para_text(tagger.paragraphs(root)[index])


def synth(path: Path, body: str) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/'
            'package/2006/content-types"><Default Extension="xml" ContentType='
            '"application/xml"/></Types>',
        )
        z.writestr(
            "word/document.xml",
            '<?xml version="1.0"?><w:document xmlns:w="%s" xmlns:mc="http://schemas.'
            'openxmlformats.org/markup-compatibility/2006" xmlns:wps="http://schemas.'
            'microsoft.com/office/word/2010/wordprocessingShape"><w:body>%s<w:sectPr/>'
            "</w:body></w:document>" % (W, body),
        )
    return path


def run(text: str, rpr: str = "") -> str:
    return '<w:r>%s<w:t xml:space="preserve">%s</w:t></w:r>' % (
        rpr and "<w:rPr>%s</w:rPr>" % rpr,
        text,
    )


def one(base: Path, **kw) -> TagPlan:
    entry = PlanEntry(
        row_id=kw.pop("row_id", "R001"),
        op=kw.pop("op", "wrap_variable"),
        paragraph_id=kw.pop("paragraph_id", "src1/body/0000"),
        **kw,
    )
    return TagPlan(base_source_id="src1", base_sha256=sha(base), entries=[entry])


# --- the spike's plan ----------------------------------------------------------------


@pytest.mark.req("AUT-5", "AUT-9")
def test_spike_plan_tags_and_base_is_untouched(tmp_path):
    base = copy_base(tmp_path)
    before = sha(base)
    out = tmp_path / "build" / "template.docx"
    results = tagger.apply_plan(base, v4_plan(), out)
    assert len(results) == 15 and all(r.uniform_formatting for r in results)
    assert sha(base) == before == sha(P1)  # AUT-9
    assert out.exists() and sha(out) != before
    assert text_of(out, 31) == (
        "Name and Title: {{ party_1_signatory_name }}, {{ party_1_signatory_title }}"
    )
    report = invariant.check(base, out, v4_plan())
    assert report.result == "PASS", [c for c in report.checks if c.status != "PASS"]
    # The same canonical document as the spike's own accepted template.
    spike = ox.open_package(S2 / "template/template.docx").xml("word/document.xml")
    mine = ox.open_package(out).xml("word/document.xml")
    assert ox.c14n(tagger.merge_split_runs(mine)) == ox.c14n(
        tagger.merge_split_runs(spike)
    )
    # Untouched parts are byte-identical.
    with zipfile.ZipFile(P1) as a, zipfile.ZipFile(out) as b:
        for n in a.namelist():
            if n != "word/document.xml":
                assert a.read(n) == b.read(n), n


@pytest.mark.req("AUT-9")
def test_refuses_to_overwrite_the_base_or_a_different_base(tmp_path):
    base = copy_base(tmp_path)
    with pytest.raises(TagRefused, match="AUT-9"):
        tagger.apply_plan(base, v4_plan(), base)
    other = copy_base(tmp_path / "x", P2) if (tmp_path / "x").mkdir() is None else None
    with pytest.raises(TagRefused) as exc:
        tagger.apply_plan(other, v4_plan(), tmp_path / "t.docx")
    assert exc.value.details["reason"] == "base hash differs"
    assert sha(base) == sha(P1)


@pytest.mark.req("AUT-9")
def test_v4_plan_fixture_shape():
    plan = v4_plan()
    assert plan.base_source_id == "src1" and plan.base_sha256 == sha(P1)
    assert [e.row_id for e in plan.entries][:3] == ["D01", "D02", "D03"]
    assert {e.op for e in plan.entries} == {"wrap_variable"}
    assert plan.entries[0].paragraph_id == "src1/body/0007"
    assert plan.scrub == []


# --- refusals: each names the location and the reason -------------------------------


def refusal(base, plan, tmp_path) -> dict:
    with pytest.raises(TagRefused) as exc:
        tagger.apply_plan(base, plan, tmp_path / "out.docx")
    assert not (tmp_path / "out.docx").exists()
    d = exc.value.details
    assert d["row_id"] in str(exc.value) and d["paragraph_id"] in str(exc.value)
    return d


@pytest.mark.req("AUT-5")
def test_refuses_field_result(tmp_path):
    base = copy_base(tmp_path)
    e = json.loads((S2 / "edge_d/d1_plan.json").read_text())["entries"][0]
    plan = TagPlan("src1", sha(base), [spike_entry(e, row="D1")])
    d = refusal(base, plan, tmp_path)
    assert d["paragraph_id"] == "src1/body/0002" and d["span"] == [106, 156]
    assert "field result" in d["reason"]


@pytest.mark.req("AUT-5")
def test_refuses_bookmark_boundary(tmp_path):
    base = copy_base(tmp_path, S2 / "edge_d/d4_p1_with_bookmark.docx")
    e = json.loads((S2 / "edge_d/d4_plan.json").read_text())["entries"][0]
    plan = TagPlan("src1", sha(base), [spike_entry(e)])
    d = refusal(base, plan, tmp_path)
    assert d["paragraph_id"] == "src1/body/0027"
    assert "bookmark" in d["reason"] and d["marker"] == "bookmarkStart"


@pytest.mark.req("AUT-5")
def test_refuses_mixed_formatting_unless_first_char(tmp_path):
    base = copy_base(tmp_path)
    e = json.loads((S2 / "edge_c/plan.json").read_text())["entries"][0]
    plan = TagPlan("src1", sha(base), [spike_entry(e, "uniform", "C1")])
    d = refusal(base, plan, tmp_path)
    assert d["paragraph_id"] == "src1/body/0059" and d["formats"] == 2
    assert "differently formatted runs" in d["reason"]
    plan = TagPlan("src1", sha(base), [spike_entry(e, "first_char", "C1")])
    (res,) = tagger.apply_plan(base, plan, tmp_path / "fc.docx")
    assert not res.uniform_formatting and "first" in res.warning
    assert invariant.check(base, tmp_path / "fc.docx", plan).result == "PASS"


@pytest.mark.req("AUT-5")
def test_refuses_existing_tracked_change(tmp_path):
    base = copy_base(tmp_path, P2)
    root = ox.open_package(base).xml("word/document.xml")
    text = tagger.para_text(tagger.paragraphs(root)[57])
    plan = one(
        base,
        paragraph_id="src1/body/0057",
        span=[0, 18],
        literal=text[:18],
        tag="{{ heading }}",
        expected_paragraph_text=text,
    )
    d = refusal(base, plan, tmp_path)
    assert d["paragraph_id"] == "src1/body/0057"
    assert "existing tracked change (ins)" in d["reason"]


@pytest.mark.req("AUT-5")
@pytest.mark.parametrize(
    "body, reason",
    [
        (
            "<w:p><w:sdt><w:sdtPr/><w:sdtContent>%s</w:sdtContent></w:sdt></w:p>"
            % run("Acme Ltd"),
            "content control",
        ),
        ("<w:p><w:hyperlink>%s</w:hyperlink></w:p>" % run("Acme Ltd"), "hyperlink"),
        (
            '<w:p>%s<w:commentRangeStart w:id="1"/>%s</w:p>'
            % (run("Acme"), run(" Ltd")),
            "commentRangeStart",
        ),
        (
            '<w:p><w:fldSimple w:instr=" MERGEFIELD x ">%s</w:fldSimple></w:p>'
            % run("Acme Ltd"),
            "field result",
        ),
    ],
)
def test_refuses_controls_hyperlinks_ranges_simple_fields(tmp_path, body, reason):
    base = synth(tmp_path / "s.docx", body)
    plan = one(
        base,
        span=[0, 8],
        literal="Acme Ltd",
        tag="{{ party }}",
        expected_paragraph_text="Acme Ltd",
    )
    assert reason in refusal(base, plan, tmp_path)["reason"]


@pytest.mark.req("AUT-5")
def test_refuses_text_box_paragraph(tmp_path):
    box = (
        '<w:p><w:r><mc:AlternateContent><mc:Choice Requires="wps"><w:drawing>'
        "<wps:txbx><w:txbxContent><w:p>%s</w:p></w:txbxContent></wps:txbx>"
        "</w:drawing></mc:Choice></mc:AlternateContent></w:r></w:p>" % run("Acme Ltd")
    )
    base = synth(tmp_path / "s.docx", box)
    plan = one(
        base,
        paragraph_id="src1/body/0001",
        span=[0, 8],
        literal="Acme Ltd",
        tag="{{ party }}",
        expected_paragraph_text="Acme Ltd",
    )
    assert "text box" in refusal(base, plan, tmp_path)["reason"]


@pytest.mark.req("AUT-5")
def test_refuses_stale_plan_and_wrong_literal(tmp_path):
    base = synth(tmp_path / "s.docx", "<w:p>%s</w:p>" % run("Acme Ltd shall pay"))
    plan = one(
        base,
        span=[0, 8],
        literal="Acme Ltd",
        tag="{{ p }}",
        expected_paragraph_text="X",
    )
    assert "paragraph text changed" in refusal(base, plan, tmp_path)["reason"]
    plan = one(
        base,
        span=[0, 4],
        literal="Acme Ltd",
        tag="{{ p }}",
        expected_paragraph_text="Acme Ltd shall pay",
    )
    assert "literal mismatch" in refusal(base, plan, tmp_path)["reason"]


@pytest.mark.req("AUT-5")
def test_hard_rule_1_tags_only_unless_wording_origin(tmp_path):
    base = synth(tmp_path / "s.docx", "<w:p>%s</w:p>" % run("Acme Ltd shall pay"))
    kw = dict(
        span=[0, 8],
        literal="Acme Ltd",
        expected_paragraph_text="Acme Ltd shall pay",
    )
    plan = one(base, tag="{{ party }} and its affiliates", **kw)
    assert "hard rule 1" in refusal(base, plan, tmp_path)["reason"]
    plan = one(
        base, tag="{{ party }} and its affiliates", wording_origin="author", **kw
    )
    tagger.apply_plan(base, plan, tmp_path / "ok.docx")
    assert (
        text_of(tmp_path / "ok.docx", 0) == "{{ party }} and its affiliates shall pay"
    )


# --- other ops ----------------------------------------------------------------------


def ops_base(tmp_path: Path) -> Path:
    cell = '<w:tc><w:tcPr><w:tcW w:w="2000" w:type="dxa"/></w:tcPr><w:p>%s</w:p></w:tc>'
    body = (
        '<w:p><w:pPr><w:pStyle w:val="Title"/></w:pPr>%s</w:p>'
        % run("AGREEMENT", "<w:b/>")
        + "<w:p>%s%s</w:p>"
        % (run("Between [insert name] and "), run("Acme Ltd", "<w:b/>"))
        + "<w:p>%s</w:p>" % run("Drafting note: delete before use.")
        + "<w:p>%s</w:p>" % run("The optional clause applies.")
        + "<w:tbl><w:tblPr/><w:tblGrid><w:gridCol/><w:gridCol/></w:tblGrid>"
        + "<w:tr>%s%s</w:tr>" % (cell % run("Item"), cell % run("Price"))
        + "<w:tr>%s%s</w:tr>" % (cell % run("Widget"), cell % run("10"))
        + "</w:tbl>"
        + "<w:p>%s</w:p>" % run("Signed for the Client")
    )
    return synth(tmp_path / "ops.docx", body)


def ops_plan(base: Path) -> TagPlan:
    E = PlanEntry
    return TagPlan(
        "src1",
        sha(base),
        [
            E(
                "R1",
                "remove_scaffolding",
                "src1/body/0001",
                [8, 21],
                "[insert name]",
                "",
                "Between [insert name] and Acme Ltd",
            ),
            E(
                "R2",
                "wrap_variable",
                "src1/body/0001",
                [26, 34],
                "Acme Ltd",
                "{{ client }}",
                "Between [insert name] and Acme Ltd",
            ),
            E(
                "R3",
                "remove_scaffolding",
                "src1/body/0002",
                [0, 33],
                "Drafting note: delete before use.",
                "",
                "Drafting note: delete before use.",
                block="p",
            ),
            E(
                "R4",
                "wrap_condition",
                "src1/body/0003",
                [0, 28],
                "The optional clause applies.",
                "{%p if optional %}",
                "The optional clause applies.",
                block="p",
            ),
            E(
                "R5",
                "loop_rows",
                "src1/body/0006",
                [0, 6],
                "Widget",
                "{%tr for item in items %}",
                "Widget",
                block="tr",
            ),
            E(
                "R6",
                "insert_control",
                "src1/body/0008",
                [10, 10],
                "",
                "{% if signed %}",
                "Signed for the Client",
            ),
            E(
                "R7",
                "insert_control",
                "src1/body/0008",
                [21, 21],
                "",
                "{% endif %}",
                "Signed for the Client",
            ),
        ],
    )


@pytest.mark.req("AUT-5", "AUT-6")
def test_every_op_tags_and_passes_the_invariant(tmp_path):
    base = ops_base(tmp_path)
    out = tmp_path / "t.docx"
    tagger.apply_plan(base, ops_plan(base), out)
    root = ox.open_package(out).xml("word/document.xml")
    texts = [tagger.para_text(p) for p in tagger.paragraphs(root)]
    assert texts == [
        "AGREEMENT",
        "Between  and {{ client }}",
        "{%p if optional %}",
        "The optional clause applies.",
        "{%p endif %}",
        "Item",
        "Price",
        "{%tr for item in items %}",
        "",
        "Widget",
        "10",
        "{%tr endfor %}",
        "",
        "Signed for{% if signed %} the Client{% endif %}",
    ]
    report = invariant.check(base, out, ops_plan(base))
    assert report.result == "PASS", [c for c in report.checks if c.status != "PASS"]
    # the tag took the bold of its literal
    client = tagger.paragraphs(root)[1]
    assert [a.rpr for a in tagger.atoms(client)][-1].count("<w:b/>") == 1


@pytest.mark.req("AUT-5")
def test_paragraph_condition_needs_paragraph_tags(tmp_path):
    base = ops_base(tmp_path)
    plan = one(
        base,
        op="wrap_condition",
        paragraph_id="src1/body/0003",
        span=[0, 28],
        literal="The optional clause applies.",
        tag="{% if optional %}",
        expected_paragraph_text="The optional clause applies.",
        block="p",
    )
    assert "paragraph tags" in refusal(base, plan, tmp_path)["reason"]


# --- both branches through the real renderer: no stray paragraphs --------------------


def _render(template: Path, context: dict, out: Path) -> Path:
    from coquill_engine.expr.environment import make_environment
    from coquill_engine.word import adapter

    adapter.render(template, context, make_environment(), out)
    return out


@pytest.mark.req("AUT-5")
def test_paragraph_condition_renders_both_branches_without_stray_paragraphs(tmp_path):
    from coquill_engine.word.structure import check_output
    from coquill_engine.word.text import docx_to_text

    base = copy_base(tmp_path)
    root = ox.open_package(base).xml("word/document.xml")
    paras = tagger.paragraphs(root)
    clause = tagger.para_text(paras[59])
    plan = one(
        base,
        op="wrap_condition",
        paragraph_id="src1/body/0059",
        span=[0, len(clause)],
        literal=clause,
        tag="{%p if include_law %}",
        expected_paragraph_text=clause,
        block="p",
    )
    tpl = tmp_path / "template.docx"
    tagger.apply_plan(base, plan, tpl)
    assert invariant.check(base, tpl, plan).result == "PASS"
    true = _render(tpl, {"include_law": True}, tmp_path / "true.docx")
    false = _render(tpl, {"include_law": False}, tmp_path / "false.docx")
    base_text = docx_to_text(base)
    assert docx_to_text(true) == base_text
    lines = base_text.split("\n")
    lines.remove(clause)
    assert docx_to_text(false) == "\n".join(lines)

    def count(path):
        return len(tagger.paragraphs(ox.open_package(path).xml("word/document.xml")))

    assert count(true) == count(base) == len(paras)
    assert count(false) == count(base) - 1
    assert check_output(true) == [] and check_output(false) == []


# --- package G's bracketed form, from a hand-written plan -----------------------------

FORM = Path(__file__).resolve().parent / "fixtures" / "bracketed_form.docx"


def form_entry(texts, row, op, idx, literal, tag="", block="inline", nth=0, **kw):
    text = texts[idx]
    start = -1
    for _ in range(nth + 1):
        start = text.find(literal, start + 1)
    assert start >= 0, (idx, literal)
    return PlanEntry(
        row,
        op,
        "src1/body/%04d" % idx,
        [start, start + len(literal)],
        literal,
        tag,
        text,
        block=block,
        **kw,
    )


def form_plan(base: Path) -> TagPlan:
    root = ox.open_package(base).xml("word/document.xml")
    texts = [tagger.para_text(p) for p in tagger.paragraphs(root)]
    E = form_entry
    entries = [
        E(texts, "R01", "wrap_variable", 1, "[•]", "{{ agreement_date }}"),
        E(
            texts,
            "R02",
            "wrap_variable",
            2,
            "[insert name of Supplier]",
            "{{ supplier_name }}",
        ),
        E(
            texts,
            "R03",
            "wrap_variable",
            3,
            "[address of Customer]",
            "{{ customer_address }}",
        ),
        E(texts, "R04", "wrap_variable", 5, "[one/two]", "{{ term_years }}"),
        E(texts, "R05", "remove_alternative", 5, "[s]"),
        E(texts, "R06", "remove_scaffolding", 7, "["),
        E(texts, "R06", "remove_scaffolding", 7, "]"),
        E(
            texts,
            "R06",
            "wrap_condition",
            7,
            texts[7],
            "{%p if pi_insurance %}",
            block="p",
        ),
        E(texts, "R07", "remove_scaffolding", 8, texts[8], block="p"),
        E(
            texts,
            "R08",
            "wrap_variable",
            9,
            "[cheque/bank transfer]",
            "{{ payment_method }}",
        ),
        E(texts, "R09", "remove_scaffolding", 9, " (delete as appropriate)"),
        E(
            texts,
            "R10",
            "wrap_variable",
            15,
            "[name of signatory]",
            "{{ signatory_name }}",
        ),
        E(
            texts,
            "R11",
            "wrap_variable",
            15,
            "[insert name of Supplier]",
            "{{ supplier_name }}",
        ),
        E(texts, "R12", "wrap_variable", 17, "[•]", "{{ signatory_title }}"),
    ]
    entries[7].literal = texts[7]
    return TagPlan("src1", sha(base), entries)


@pytest.mark.req("AUT-5", "AUT-6", "AUT-13")
def test_bracketed_form_tags_from_a_hand_written_plan(tmp_path):
    from coquill_engine.authoring import redline

    base = copy_base(tmp_path, FORM)
    plan = form_plan(base)
    out = tmp_path / "template.docx"
    tagger.apply_plan(base, plan, out)
    report = invariant.check(base, out, plan)
    assert report.result == "PASS", [c for c in report.checks if c.status != "PASS"]
    root = ox.open_package(out).xml("word/document.xml")
    texts = [tagger.para_text(p) for p in tagger.paragraphs(root)]
    assert texts[2].startswith(
        "{{ supplier_name }}, a company incorporated in [Singapore]*"
    )
    assert texts[5].endswith("{{ term_years }} year.")
    assert texts[7:10] == [
        "{%p if pi_insurance %}",
        "The Supplier shall maintain professional indemnity insurance of not less "
        "than SGD 1,000,000 throughout the term.",
        "{%p endif %}",
    ]
    assert texts[10] == "Payment shall be made by {{ payment_method }}."
    # The form already holds an evidence comment: the redline keeps it beside
    # CoQuill's own, and passes in redline form.
    red = redline.make_redline(base, plan, tmp_path / "redline.docx")
    rep = invariant.check(base, red, plan)
    assert rep.result == "PASS", [c for c in rep.checks if c.status != "PASS"]
    # Accept strips every comment, so the scrub of comments must be declared.
    acc = redline.accept(red, tmp_path / "accepted.docx", plan)
    assert invariant.check(base, acc, plan).result == "FAIL"
    plan.scrub = ["part:comments"]
    assert invariant.check(base, acc, plan).result == "PASS"


@pytest.mark.req("AUT-5")
@pytest.mark.parametrize(
    "idx, literal, span, reason",
    [
        (2, "Singapore]*", None, "commentRangeEnd"),  # crosses the evidence comment
        (10, "2", [66, 67], "field result"),  # the REF field's displayed result
    ],
)
def test_bracketed_form_barriers_refuse(tmp_path, idx, literal, span, reason):
    base = copy_base(tmp_path, FORM)
    root = ox.open_package(base).xml("word/document.xml")
    texts = [tagger.para_text(p) for p in tagger.paragraphs(root)]
    entry = form_entry(texts, "B1", "wrap_variable", idx, literal, "{{ x }}")
    if span:
        entry.span = span
    plan = TagPlan("src1", sha(base), [entry])
    d = refusal(base, plan, tmp_path)
    assert reason in d["reason"] and d["paragraph_id"] == "src1/body/%04d" % idx


@pytest.mark.req("AUT-5")
def test_span_inside_a_range_is_safe(tmp_path):
    # [Singapore] is exactly the comment's range, and paragraph 6 lies inside
    # the _Ref bookmark: tagging within a range keeps both of its markers.
    base = copy_base(tmp_path, FORM)
    root = ox.open_package(base).xml("word/document.xml")
    texts = [tagger.para_text(p) for p in tagger.paragraphs(root)]
    plan = TagPlan(
        "src1",
        sha(base),
        [
            form_entry(texts, "S1", "wrap_variable", 2, "[Singapore]", "{{ place }}"),
            form_entry(texts, "S2", "wrap_variable", 6, "48,000", "{{ fee }}"),
        ],
    )
    tagger.apply_plan(base, plan, tmp_path / "ok.docx")
    assert invariant.check(base, tmp_path / "ok.docx", plan).result == "PASS"
    from coquill_engine.word.structure import check_output

    codes = {f.code for f in check_output(tmp_path / "ok.docx")}
    assert not codes & {"OUT005", "OUT006"}  # no orphan or duplicate anchors
