"""S1 extract: paragraph model, stable ids, signals; author status (AUT-1, AUT-3, AUT-9)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures"))

import g_helpers as g  # noqa: E402

from coquill_engine.authoring.extract import build_model  # noqa: E402


@pytest.fixture(autouse=True)
def _now(monkeypatch):
    monkeypatch.setenv("COQUILL_NOW", g.NOW)


check_model = g.check_model


@pytest.mark.req("AUT-3")
@pytest.mark.parametrize("doc", g.CORPUS_DOCS, ids=lambda p: p.name)
def test_model_invariants_over_the_corpus(doc):
    model = build_model(doc, "src1", g.sha(doc))
    assert model.paragraphs
    check_model(model)
    # the ids index the same w:p as the census and SourceLocation.paragraph
    import zipfile

    from coquill_engine.word.text import all_paragraphs, parse

    with zipfile.ZipFile(doc) as z:
        n = len(all_paragraphs(parse(z.read("word/document.xml"))))
    assert sum(1 for p in model.paragraphs if "/body/" in p.id) == n


@pytest.mark.req("AUT-3")
def test_ids_match_the_spike2_tag_plan_oracle():
    """Package I addresses p1 with spike 2's paragraph indexes (§12.5)."""
    plan = json.loads((g.CORPUS / "spike2" / "plan" / "tag_plan.json").read_text())
    model = build_model(g.P1, "src1", g.sha(g.P1))
    by_id = {p.id: p for p in model.paragraphs}
    assert plan["entries"]
    for e in plan["entries"]:
        p = by_id["src1/body/%04d" % e["location"]["idx"]]
        assert p.text == e["expected_paragraph_text"]
        assert p.text[e["start"] : e["end"]] == e["literal"]
        assert p.location.path == e["location"]["path"]


@pytest.mark.req("AUT-3")
def test_headers_footers_and_execution_blocks_in_p1():
    model = build_model(g.P1, "src1", g.sha(g.P1))
    stories = {p.id.split("/")[1] for p in model.paragraphs}
    assert {"body", "header1", "footer1"} <= stories
    blocks = [
        p.id for p in model.paragraphs for s in p.signals if s.kind == "execution_block"
    ]
    assert "src1/body/0027" in blocks and "src1/body/0040" in blocks
    assert {"NDA", "Discloser", "Recipient"} <= set(model.defined_terms)


@pytest.mark.req("AUT-3")
def test_tracked_insertion_is_rejected_in_the_base_view():
    """p2 is refused at intake; build_model still reads it with insertions
    rejected, which package H uses for alignment fixtures."""
    import zipfile

    from coquill_engine.word.text import all_paragraphs, paragraph_text, parse, wq

    model = build_model(g.P2, "src2", g.sha(g.P2))
    with zipfile.ZipFile(g.P2) as z:
        paras = all_paragraphs(parse(z.read("word/document.xml")))
    idx = next(i for i, p in enumerate(paras) if p.find(".//" + wq("ins")) is not None)
    visible = paragraph_text(paras[idx])  # insertions accepted
    base = model.paragraphs[idx].text
    assert base != visible and len(base) < len(visible)


@pytest.mark.req("AUT-1", "AUT-9")
def test_full_run_keeps_sources_unchanged_and_status_resumes(tmp_path, capsys):
    root = g.project(tmp_path)
    docs = [g.FORM, *g.DRAFTS]
    before = [g.sha(d) for d in docs]
    code, _ = g.intake(root, "Multi", docs, capsys, tmp_path)
    assert code == 0
    code, resp = g.extract(root, "Multi", capsys)
    assert code == 0 and resp["payload"]["stage"] == "S1"
    d = root / "authoring" / "Multi"
    assert sorted(p.name for p in (d / "extract").iterdir()) == [
        "src1.json",
        "src2.json",
        "src3.json",
    ]
    for i, doc in enumerate(docs, 1):
        model = g.load_model(root, "Multi", f"src{i}")
        assert model.source_sha256 == g.sha(doc)
        check_model(model)
        assert g.sha(d / "sources" / f"src{i}.docx") == g.sha(doc)
    assert [g.sha(x) for x in docs] == before  # originals never touched
    # a fresh process: author status reports the stage reached and what is next
    env = dict(
        os.environ,
        PYTHONPATH=os.pathsep.join([str(g.REPO / "engine"), str(g.REPO / "vendor")]),
        COQUILL_NOW=g.NOW,
    )
    out = subprocess.run(
        [
            sys.executable,
            "-m",
            "coquill_engine",
            "author",
            "status",
            "author/Multi",
            "--project",
            str(root),
        ],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(tmp_path),
    )
    assert out.returncode == 0, out.stdout + out.stderr
    assert out.stdout.startswith(
        "state: authoring  mode: author  workspace: author/Multi"
    )
    assert "stage: S2 (pending)" in out.stdout
    assert "summary: stage reached: S1 extract" in out.stdout
    assert "`author propose author/Multi`" in out.stdout
    out = subprocess.run(
        [
            sys.executable,
            "-m",
            "coquill_engine",
            "author",
            "status",
            "--project",
            str(root),
            "--json",
        ],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(tmp_path),
    )
    listing = json.loads(out.stdout)["payload"]["table"]
    assert listing[1][:3] == ["author/Multi", "S1", "S2 (pending)"]


@pytest.mark.req("AUT-1")
def test_status_errors(tmp_path, capsys):
    root = g.project(tmp_path)
    code, resp = g.status(root, "Nothing", capsys)
    assert code == 6
    code, resp = g.cli(
        ["author", "status", "nda_2026-11-29_01", "--project", str(root)], capsys
    )
    assert code == 7 and resp["error"]["code"] == "E_MODE"
    code, resp = g.extract(root, "Nothing", capsys)
    assert code == 6
    code, resp = g.status(root, None, capsys)
    assert code == 0 and resp["payload"]["table"] == []


@pytest.mark.req("AUT-9")
def test_changed_workspace_copy_is_refused(tmp_path, capsys):
    root = g.project(tmp_path)
    assert g.intake(root, "Form", [g.FORM], capsys, tmp_path)[0] == 0
    copy = root / "authoring" / "Form" / "sources" / "src1.docx"
    copy.write_bytes(copy.read_bytes() + b"x")
    code, resp = g.extract(root, "Form", capsys)
    assert code == 5 and "changed since intake" in resp["error"]["message"]


@pytest.mark.req("AUT-3")
def test_every_corpus_docx_extracts():
    docs = sorted(g.CORPUS.rglob("*.docx"))
    assert len(docs) > 50
    footnotes = 0
    for doc in docs:
        model = build_model(doc, "src1", "x")
        check_model(model)
        footnotes += sum(
            1 for p in model.paragraphs for s in p.signals if s.kind == "footnote"
        )
    assert footnotes > 0


def _probe_doc(path):
    """Text box, content control, hidden text and a MERGEFIELD, written through
    word.ox (none of these occur in the corpus)."""
    import docx

    from coquill_engine.word import ox

    d = docx.Document()
    d.add_paragraph("Box follows: ")
    d.add_paragraph("Visible ")
    d.add_paragraph("Dear ")
    d.save(path)
    pkg = ox.open_package(path)
    root = pkg.xml("word/document.xml")
    body = root.find(ox.q("w:body"))
    p0, p1, p2 = [p for p in body if p.tag == ox.q("w:p")][:3]

    def el(parent, name, text=None, **attrs):
        e = parent.makeelement(
            ox.q(name), {ox.q("w:" + k): v for k, v in attrs.items()}
        )
        parent.append(e)
        if text is not None:
            e.text = text
        return e

    # p0: a VML text box holding one paragraph, then a run-level content control
    r = el(p0, "w:r")
    pict = el(r, "w:pict")
    shape = pict.makeelement("{urn:schemas-microsoft-com:vml}shape", {})
    pict.append(shape)
    box = shape.makeelement("{urn:schemas-microsoft-com:vml}textbox", {})
    shape.append(box)
    tx = el(box, "w:txbxContent")
    el(el(el(tx, "w:p"), "w:r"), "w:t", "[insert box text]")
    sdt = el(p0, "w:sdt")
    el(el(sdt, "w:sdtPr"), "w:tag", val="party")
    el(el(el(sdt, "w:sdtContent"), "w:r"), "w:t", "Example Pte. Ltd.")
    # p1: hidden run
    r = el(p1, "w:r")
    el(el(r, "w:rPr"), "w:vanish")
    el(r, "w:t", "secret")
    # p2: MERGEFIELD as a simple field
    fs = el(p2, "w:fldSimple", instr=" MERGEFIELD client_name ")
    el(el(fs, "w:r"), "w:t", "«client_name»")
    pkg.set_xml("word/document.xml", root)
    pkg.save(path)
    return path


@pytest.mark.req("AUT-3")
def test_textbox_control_hidden_and_merge_field(tmp_path):
    doc = _probe_doc(tmp_path / "probe.docx")
    model = build_model(doc, "src1", g.sha(doc))
    check_model(model)
    by = {p.id: p for p in model.paragraphs}
    outer, inner = by["src1/body/0000"], by["src1/body/0001"]
    assert outer.text == "Box follows: Example Pte. Ltd."  # box text excluded
    assert inner.in_textbox and inner.text == "[insert box text]"
    assert [s.shape for s in inner.signals if s.kind == "bracket"] == ["blank"]
    (cc,) = [b for b in outer.barriers if b["kind"] == "content_control"]
    assert cc["tag"] == "party"
    assert outer.text[cc["span"][0] : cc["span"][1]] == "Example Pte. Ltd."
    hidden = by["src1/body/0002"]
    assert hidden.text == "Visible secret" and hidden.hidden_spans == [[8, 14]]
    merge = by["src1/body/0003"]
    (m,) = [s for s in merge.signals if s.kind == "merge_field"]
    assert m.text == "«client_name»" and m.detail["target"] == "client_name"
    # the census agrees on what is there
    from coquill_engine.word.census import census

    got = {i.construct for i in census(doc, source_id="src1").items}
    assert {"textbox", "content_control", "hidden_text", "field:MERGEFIELD"} <= got
