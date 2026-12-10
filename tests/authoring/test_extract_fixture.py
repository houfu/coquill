"""The shared bracketed-form fixture: reproducible, and every planted feature
is extracted where fixtures/README.md says (AUT-2, AUT-3)."""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures"))

import g_helpers as g  # noqa: E402
import make_bracketed_form  # noqa: E402

from coquill_engine.authoring.extract import build_model  # noqa: E402


@pytest.fixture(scope="module")
def model():
    return build_model(g.FORM, "src1", g.sha(g.FORM))


def para(model, n):
    return model.paragraphs[n]


def sig(model, n, kind, shape=None):
    return [
        s
        for s in para(model, n).signals
        if s.kind == kind and (shape is None or s.shape == shape)
    ]


@pytest.mark.req("AUT-2", "AUT-3")
def test_generator_reproduces_the_committed_fixture(tmp_path):
    out = make_bracketed_form.build(tmp_path / "form.docx")
    with zipfile.ZipFile(out) as a, zipfile.ZipFile(g.FORM) as b:
        assert a.namelist() == b.namelist()
        for name in a.namelist():
            assert a.read(name) == b.read(name), name


@pytest.mark.req("AUT-3")
def test_planted_brackets(model):
    p = lambda n: para(model, n).text  # noqa: E731
    assert [s.text for s in sig(model, 1, "bracket", "blank")] == ["[•]"]
    assert [s.text for s in sig(model, 2, "bracket", "blank")] == [
        "[insert name of Supplier]"
    ]
    (d,) = sig(model, 2, "bracket", "default")
    assert d.text == "[Singapore]" and d.detail["footnote_marker"] == "*"
    assert [s.text for s in sig(model, 3, "underscore_blank")] == ["________"]
    alts = sig(model, 5, "bracket", "alternatives")
    assert [(s.text, s.detail["options"]) for s in alts] == [
        ("[one/two]", ["one", "two"]),
        ("[s]", ["year", "years"]),
    ]
    (o,) = sig(model, 7, "bracket", "optional")
    assert o.detail.get("whole_paragraph") is True and o.span == [0, len(p(7))]
    assert [s.shape for s in sig(model, 8, "bracket")] == ["drafting_note"]
    (c,) = sig(model, 9, "bracket", "alternatives")
    assert "delete_as_appropriate" in c.detail
    # citations and editorial brackets must not be proposed
    assert sorted((s.text, s.shape) for s in sig(model, 12, "bracket")) == [
        ("[12]", "excluded"),
        ("[2099]", "excluded"),
        ("[sic]", "excluded"),
        ("[t]", "excluded"),
    ]


@pytest.mark.req("AUT-3")
def test_planted_signals(model):
    assert model.defined_terms == {
        "Agreement": "src1/body/0001",
        "Supplier": "src1/body/0002",
        "Customer": "src1/body/0003",
        "Services": "src1/body/0005",
    }
    (cm,) = sig(model, 2, "comment")
    assert cm.text == "[Singapore]"
    assert cm.detail["text"] == "Check the place of incorporation with the client."
    assert "Fixture Reviewer" not in str(cm.detail)
    wf = sig(model, 6, "words_figures")
    assert [(s.detail["value"], s.detail["currency"]) for s in wf] == [
        (48000, "SGD"),
        (30, None),
    ]
    (x,) = sig(model, 10, "xref_field")
    assert x.text == "2" and x.detail["target"] == make_bracketed_form.REF_BOOKMARK
    assert {"kind": "field", "field": "REF"}.items() <= para(model, 10).barriers[
        0
    ].items()
    assert para(model, 6).barriers == [
        {
            "kind": "bookmark",
            "name": make_bracketed_form.REF_BOOKMARK,
            "span": [0, len(para(model, 6).text)],
        }
    ]
    (h,) = sig(model, 11, "highlight")
    assert h.text == "1 March 2027" and h.detail["color"] == "yellow"
    ex = [n for n in range(len(model.paragraphs)) if sig(model, n, "execution_block")]
    assert ex == [14, 15, 16, 17, 18]
    labels = [p.numbering["label"] if p.numbering else None for p in model.paragraphs]
    assert labels[5:14] == ["1.", "2.", "3.", None, "4.", "5.", "6.", "7.", "8."]
    assert para(model, 10).text.endswith("clause 2.")  # the REF result agrees


@pytest.mark.req("AUT-3")
def test_fragmented_runs_merge(model):
    from coquill_engine.word.text import all_paragraphs, parse, wq

    with zipfile.ZipFile(g.FORM) as z:
        xml_p = all_paragraphs(parse(z.read("word/document.xml")))[13]
    runs = xml_p.findall(wq("r"))
    assert len(runs) == 4 and xml_p.findall(wq("proofErr"))
    assert len({r.get(wq("rsidR")) for r in runs}) == 4
    p = para(model, 13)
    assert len(p.runs) == 1 and (p.runs[0].start, p.runs[0].end) == (0, len(p.text))
    (d,) = sig(model, 13, "bracket", "default")
    assert d.text == "[Singapore]"


@pytest.mark.req("AUT-3")
def test_fixture_census_handles_everything():
    from coquill_engine.word.census import census

    rep = census(g.FORM, source_id="src1")
    assert not rep.refused
    assert rep.dirtiness["automatic_numbering"] == 8
    got = {i.construct for i in rep.items}
    assert {"comments", "bookmark", "field:REF"} <= got
