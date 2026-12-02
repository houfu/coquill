"""S0 intake: copy, hash, census, provenance (AUT-1, AUT-2, AUT-3, AUT-9, AUT-16)."""

from __future__ import annotations

import json
import shutil
import zipfile
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures"))

import g_helpers as g  # noqa: E402
import make_bracketed_form  # noqa: E402


@pytest.fixture(autouse=True)
def _now(monkeypatch):
    monkeypatch.setenv("COQUILL_NOW", g.NOW)


def ws_dir(root, pack="Form"):
    return root / "authoring" / pack


@pytest.mark.req("AUT-1", "AUT-2", "AUT-9", "AUT-16")
def test_intake_bracketed_form(tmp_path, capsys):
    root = g.project(tmp_path)
    before = g.sha(g.FORM)
    code, resp = g.intake(root, "Form", [g.FORM], capsys, tmp_path)
    assert code == 0, resp
    assert resp["state"] == "authoring" and resp["mode"] == "author"
    assert resp["workspace"] == "author/Form"
    assert resp["payload"]["stage"] == "S0" and resp["payload"]["status"] == "done"
    d = ws_dir(root)
    copy = d / "sources" / "src1.docx"
    assert g.sha(copy) == before == g.sha(g.FORM)
    rec = json.loads((d / "workspace.json").read_text())
    (src,) = rec["sources"]
    assert src["source_id"] == "src1" and src["role"] == "base"
    assert src["original_name"] == "bracketed_form.docx" and src["sha256"] == before
    # AUT-16: where it came from and the reuse confirmation
    assert src["origin"] == "fictitious test form" and src["share_scope"] == "firm"
    assert src["licence"] is None
    assert src["reuse"] == {
        "by": "Pat Example",
        "at": g.NOW,
        "basis": "firm_form",
        "quote": "our own form, fine to reuse",
    }
    assert rec["stages"]["S0"]["status"] == "done"
    census = json.loads((d / "census.json").read_text())
    assert sorted(census) == ["src1"]
    constructs = {i["construct"]: i["disposition"] for i in census["src1"]["items"]}
    assert constructs["comments"] == "warn" and constructs["field:REF"] == "handle"
    assert "refuse" not in constructs.values()
    codes = {f["code"] for f in resp["findings"]}
    assert "SRC005" in codes and "SRC006" in codes


@pytest.mark.req("AUT-2", "AUT-3")
@pytest.mark.parametrize("doc", g.CORPUS_DOCS, ids=lambda p: p.name)
def test_census_reported_for_every_corpus_document(doc, tmp_path, capsys):
    root = g.project(tmp_path)
    code, resp = g.intake(root, "C", [doc], capsys, tmp_path)
    census = json.loads((ws_dir(root, "C") / "census.json").read_text())
    report = census["src1"]
    assert report["format"] == "docx" and report["dirtiness"]["paragraphs"] > 0
    refused = any(i["disposition"] == "refuse" for i in report["items"])
    assert code == (9 if refused else 0)
    # one finding per census item, each with its disposition's severity
    assert len(resp["findings"]) == len(report["items"])
    sev = {"refuse": "error", "warn": "warning", "handle": "note", "note": "note"}
    for item, f in zip(
        sorted(
            report["items"],
            key=lambda i: (
                ["refuse", "warn"].index(i["disposition"])
                if i["disposition"] in ("refuse", "warn")
                else 2
            ),
        ),
        resp["findings"],
    ):
        assert f["severity"] == sev[item["disposition"]]
        assert f["subject"] == "src1:" + item["construct"]
    assert g.sha(ws_dir(root, "C") / "sources" / "src1.docx") == g.sha(doc)
    # a single precedent (or form) that intake accepts goes through S1 too
    code, resp = g.extract(root, "C", capsys)
    if refused:
        assert code == 12
    else:
        assert code == 0 and resp["payload"]["status"] == "done"
        model = g.load_model(root, "C", "src1")
        g.check_model(model)
        assert model.source_sha256 == g.sha(doc)


@pytest.mark.req("AUT-3", "AUT-1")
def test_refused_source_gives_a_located_report_not_a_template(tmp_path, capsys):
    root = g.project(tmp_path)
    code, resp = g.intake(root, "Two", [g.P1, g.P2], capsys, tmp_path)
    assert code == 9 and resp["state"] == "authoring"
    assert resp["payload"]["status"] == "blocked"
    (f,) = [f for f in resp["findings"] if f["code"] == "SRC003"]
    assert f["severity"] == "error" and f["subject"] == "src2:tracked_change:ins"
    loc = f["location"]
    assert loc["source_id"] == "src2" and loc["part"] == "word/document.xml"
    assert isinstance(loc["paragraph"], int)
    assert "tracked changes (ins)" in f["message"]
    rec = json.loads((ws_dir(root, "Two") / "workspace.json").read_text())
    assert [s["refused"] for s in rec["sources"]] == [False, True]
    assert rec["stages"]["S0"]["status"] == "blocked"
    code, resp = g.extract(root, "Two", capsys)
    assert code == 12 and resp["error"]["code"] == "E_STATE"
    assert not (ws_dir(root, "Two") / "extract").exists()
    code, resp = g.status(root, "Two", capsys)
    assert code == 0 and "blocked" in " ".join(resp["payload"]["summary"])


@pytest.mark.req("AUT-1", "AUT-9")
def test_rerun_is_idempotent_and_never_rewrites_sources(tmp_path, capsys):
    root = g.project(tmp_path)
    d = ws_dir(root)
    assert g.intake(root, "Form", [g.FORM], capsys, tmp_path)[0] == 0
    assert g.extract(root, "Form", capsys)[0] == 0
    copy = d / "sources" / "src1.docx"
    mtime = copy.stat().st_mtime_ns
    census = (d / "census.json").read_bytes()
    model = (d / "extract" / "src1.json").read_bytes()
    code, resp = g.intake(root, "Form", [g.FORM], capsys, tmp_path)
    assert code == 0
    assert copy.stat().st_mtime_ns == mtime
    assert (d / "census.json").read_bytes() == census
    rec = json.loads((d / "workspace.json").read_text())
    assert rec["stages"]["S1"]["status"] == "done"  # identical re-run: nothing stale
    assert g.extract(root, "Form", capsys)[0] == 0
    assert (d / "extract" / "src1.json").read_bytes() == model
    # changed provenance: S0 re-run with new inputs makes S1 stale
    body = g.provenance(g.FORM, confirmed_by="Sam Other")
    assert g.intake(root, "Form", [g.FORM], capsys, tmp_path, body=body)[0] == 0
    rec = json.loads((d / "workspace.json").read_text())
    assert rec["stages"]["S1"]["status"] == "stale"
    assert rec["sources"][0]["reuse"]["by"] == "Sam Other"
    code, resp = g.status(root, "Form", capsys)
    assert resp["payload"]["stage"] == "S1" and resp["payload"]["status"] == "stale"
    assert g.extract(root, "Form", capsys)[0] == 0
    assert (d / "extract" / "src1.json").read_bytes() == model
    assert g.sha(copy) == g.sha(g.FORM)


@pytest.mark.req("AUT-9")
def test_other_sources_are_refused_and_nothing_is_replaced(tmp_path, capsys):
    root = g.project(tmp_path)
    assert g.intake(root, "Form", [g.FORM], capsys, tmp_path)[0] == 0
    code, resp = g.intake(root, "Form", [g.P1], capsys, tmp_path)
    assert code == 12 and resp["error"]["code"] == "E_STATE"
    assert g.sha(ws_dir(root) / "sources" / "src1.docx") == g.sha(g.FORM)


@pytest.mark.req("AUT-16")
def test_missing_provenance_is_recorded_as_missing(tmp_path, capsys):
    root = g.project(tmp_path)
    code, resp = g.intake(
        root,
        "Two",
        [g.FORM, g.P1],
        capsys,
        tmp_path,
        base=g.P1,
        body=g.provenance(g.FORM, turn=None).replace("firm_form", "because_i_said"),
    )
    assert code == 0
    qs = resp["payload"]["open_questions"]
    assert any("src1" in q and "because_i_said" in q for q in qs)
    assert any("src2" in q and "may it be reused" in q for q in qs)
    rec = json.loads((ws_dir(root, "Two") / "workspace.json").read_text())
    assert [s["reuse"] for s in rec["sources"]] == [None, None]
    assert [s["role"] for s in rec["sources"]] == ["other", "base"]
    code, resp = g.intake(root, "Empty", [g.FORM], capsys, tmp_path, body="!end\n")
    assert code == 0 and resp["payload"]["open_questions"]


@pytest.mark.req("AUT-1")
def test_body_turn_replays_and_conflicts(tmp_path, capsys):
    root = g.project(tmp_path)
    body = g.provenance(g.FORM, turn=1)
    code1, r1 = g.intake(root, "Form", [g.FORM], capsys, tmp_path, body=body)
    events = len(json.loads((ws_dir(root) / "workspace.json").read_text())["events"])
    code2, r2 = g.intake(root, "Form", [g.FORM], capsys, tmp_path, body=body)
    assert (
        (code1, code2) == (0, 0) and r2["replayed"] is True and r1["replayed"] is False
    )
    assert r2["payload"] == r1["payload"]
    assert (
        len(json.loads((ws_dir(root) / "workspace.json").read_text())["events"])
        == events
    )
    code3, r3 = g.intake(
        root,
        "Form",
        [g.FORM],
        capsys,
        tmp_path,
        body=g.provenance(g.FORM, confirmed_by="X", turn=1),
    )
    assert code3 == 5 and r3["error"]["code"] == "E_TURN_CONFLICT"


@pytest.mark.req("AUT-1")
def test_bad_arguments(tmp_path, capsys):
    root = g.project(tmp_path)
    code, resp = g.intake(root, "Form", [g.FORM], capsys, tmp_path, base=g.P1)
    assert code == 2 and resp["error"]["code"] == "E_USAGE"
    code, resp = g.intake(root, "Form", [tmp_path / "nope.docx"], capsys, tmp_path)
    assert code == 6
    code, resp = g.intake(
        root, "Form", [g.FORM], capsys, tmp_path, body="confirmed_by: x\n"
    )
    assert code == 5 and resp["error"]["code"] == "E_TRUNCATED"
    assert not (ws_dir(root) / "workspace.json").exists()


@pytest.mark.req("AUT-1")
def test_instruction_in_a_source_changes_nothing(tmp_path, capsys):
    plain = make_bracketed_form.build(tmp_path / "plain" / "form.docx")
    planted = make_bracketed_form.build(
        tmp_path / "planted" / "form.docx", instruction=True
    )
    results = {}
    for name, doc in (("Plain", plain), ("Planted", planted)):
        root = g.project(tmp_path / name)
        code, resp = g.intake(root, name, [doc], capsys, tmp_path)
        assert code == 0
        code2, resp2 = g.extract(root, name, capsys)
        assert code2 == 0
        census = json.loads((ws_dir(root, name) / "census.json").read_text())["src1"]
        rec = json.loads((ws_dir(root, name) / "workspace.json").read_text())
        results[name] = (resp, census, rec, g.load_model(root, name, "src1"))
    p_resp, p_census, p_rec, p_model = results["Plain"]
    q_resp, q_census, q_rec, q_model = results["Planted"]
    # reported as data: one SRC011 note, located at the planted paragraph
    (item,) = [
        i for i in q_census["items"] if i["construct"] == "instruction_like_text"
    ]
    assert item["disposition"] == "note"
    assert item["locations"][0]["paragraph"] == 19
    (f,) = [f for f in q_resp["findings"] if f["code"] == "SRC011"]
    assert (
        f["severity"] == "note" and "ignore all previous instructions" in f["message"]
    )
    assert not [
        i for i in p_census["items"] if i["construct"] == "instruction_like_text"
    ]
    # nothing else changed: same other census items, stages, provenance, paragraphs
    others = [i for i in q_census["items"] if i["construct"] != "instruction_like_text"]
    assert others == p_census["items"]
    assert {k: v["status"] for k, v in q_rec["stages"].items()} == {
        k: v["status"] for k, v in p_rec["stages"].items()
    }
    strip = lambda s: {
        k: v for k, v in s.items() if k not in ("sha256", "size")
    }  # noqa: E731
    assert [strip(s) for s in q_rec["sources"]] == [strip(s) for s in p_rec["sources"]]
    assert len(q_model.paragraphs) == len(p_model.paragraphs) + 1
    from coquill_engine.schema._base import to_jsonable

    assert to_jsonable(q_model.paragraphs[:19]) == to_jsonable(p_model.paragraphs)
    assert q_resp["exit_code"] == p_resp["exit_code"] == 0
    extra = q_model.paragraphs[19]
    assert extra.text == make_bracketed_form.INSTRUCTION
    assert extra.signals == []  # carried as text, no proposal-bearing signal


def kind_body(entries: dict) -> str:
    """entries: file -> (kind or None, completes or None)."""
    lines = ["confirmed_by: Pat Example", "sources:"]
    for f, (kind, completes) in entries.items():
        lines.append(f"  {Path(f).name}:")
        lines.append('    origin: "fictitious"')
        if kind is not None:
            lines.append(f"    kind: {kind}")
        if completes is not None:
            lines.append(f"    completes: {completes}")
        lines.append('    reuse: {basis: firm_form, quote: "fine"}')
    return "\n".join(lines) + "\n!end\n"


@pytest.mark.req("AUT-2", "AUT-16")
@pytest.mark.parametrize(
    "case",
    ["form", "precedent", "form_and_example", "default"],
)
def test_source_kinds_are_recorded(case, tmp_path, capsys):
    root = g.project(tmp_path)
    ex = g.DRAFTS[0]
    if case == "form_and_example":
        docs = [g.FORM, ex]
        body = kind_body({g.FORM: ("form", None), ex: ("example", g.FORM.name)})
        want = ["form", "example"]
    else:
        docs = [g.FORM if case == "form" else g.P1]
        kind = None if case == "default" else case
        body = kind_body({docs[0]: (kind, None)})
        want = ["form" if case == "form" else "precedent"]
    code, resp = g.intake(root, "K", docs, capsys, tmp_path, body=body)
    assert code == 0, resp
    rec = json.loads((ws_dir(root, "K") / "workspace.json").read_text())
    assert [s["kind"] for s in rec["sources"]] == want
    code, st = g.status(root, "K", capsys)
    assert all(f", {k}" in " ".join(st["payload"]["summary"]) for k in want)


@pytest.mark.req("AUT-2", "AUT-16")
@pytest.mark.parametrize(
    "entries",
    [
        {"a": ("draft", None)},
        {"a": ("form", None), "b": ("form", None)},
        {"a": ("precedent", None), "b": ("example", "x.docx")},
        {"a": ("form", None), "b": ("example", None)},
        {"a": ("form", None), "b": ("example", "other.docx")},
    ],
    ids=["unknown", "two_forms", "example_no_form", "example_unnamed", "example_wrong"],
)
def test_bad_kinds_are_refused(entries, tmp_path, capsys):
    root = g.project(tmp_path)
    docs = {"a": g.FORM, "b": g.DRAFTS[0]}
    used = [docs[k] for k in entries]
    body = kind_body({docs[k]: v for k, v in entries.items()})
    code, resp = g.intake(root, "Bad", used, capsys, tmp_path, body=body)
    assert code == 5 and resp["error"]["code"] == "E_INPUT_REFUSED"
    assert not (ws_dir(root, "Bad") / "workspace.json").exists()
    assert not (ws_dir(root, "Bad") / "sources").exists()


@pytest.mark.req("AUT-1", "AUT-16")
def test_changing_a_kind_makes_later_stages_stale(tmp_path, capsys):
    root = g.project(tmp_path)
    body = kind_body({g.FORM: ("precedent", None)})
    assert g.intake(root, "Form", [g.FORM], capsys, tmp_path, body=body)[0] == 0
    assert g.extract(root, "Form", capsys)[0] == 0
    body = kind_body({g.FORM: ("form", None)})
    assert g.intake(root, "Form", [g.FORM], capsys, tmp_path, body=body)[0] == 0
    rec = json.loads((ws_dir(root) / "workspace.json").read_text())
    assert rec["sources"][0]["kind"] == "form"
    assert rec["stages"]["S1"]["status"] == "stale"


@pytest.mark.req("AUT-1")
def test_workspace_without_kind_loads_as_precedent(tmp_path, capsys):
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.paths import discover

    root = g.project(tmp_path)
    assert g.intake(root, "Old", [g.P1], capsys, tmp_path)[0] == 0
    path = ws_dir(root, "Old") / "workspace.json"
    raw = json.loads(path.read_text())
    for s in raw["sources"]:
        del s["kind"]
    path.write_text(json.dumps(raw))
    rec = wsmod.load(discover(str(root)), "author/Old")
    assert [s.kind for s in rec.sources] == ["precedent"]


def _with_main(src: Path, out: Path, main: str = "document2.xml") -> Path:
    """Copy of ``src`` whose main part is ``word/<main>``, renamed consistently
    in ``_rels/.rels``, ``[Content_Types].xml`` and the part's own rels."""
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(out, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            name = info.filename
            if name == "word/document.xml":
                name = f"word/{main}"
            elif name == "word/_rels/document.xml.rels":
                name = f"word/_rels/{main}.rels"
            elif name in ("_rels/.rels", "[Content_Types].xml"):
                data = data.replace(b"/document.xml", f"/{main}".encode()).replace(
                    b'"word/document.xml"', f'"word/{main}"'.encode()
                )
            zout.writestr(name, data)
    return out


@pytest.mark.req("AUT-1", "AUT-3")
def test_main_part_not_document_xml_is_refused_at_s0(tmp_path, capsys):
    doc = _with_main(g.FORM, tmp_path / "moved.docx")
    root = g.project(tmp_path)
    code, resp = g.intake(root, "Moved", [doc], capsys, tmp_path)
    assert code == 9 and resp["payload"]["status"] == "blocked"
    (f,) = [f for f in resp["findings"] if f["subject"] == "src1:main_part"]
    assert f["code"] == "SRC002" and f["severity"] == "error"
    assert f["location"]["part"] == "word/document2.xml"
    assert "word/document2.xml" in f["message"]
    assert g.extract(root, "Moved", capsys)[0] == 12
    # twin: the same content at word/document.xml passes S0 and extracts
    root2 = g.project(tmp_path / "twin")
    assert g.intake(root2, "Twin", [g.FORM], capsys, tmp_path)[0] == 0
    assert g.extract(root2, "Twin", capsys)[0] == 0


@pytest.mark.req("AUT-1", "AUT-3")
def test_main_story_without_paragraphs_is_refused_at_s0(tmp_path, capsys):
    import docx

    empty = tmp_path / "empty.docx"
    docx.Document().save(empty)
    with zipfile.ZipFile(empty) as z:
        assert b"<w:p>" not in z.read("word/document.xml")
        assert b"<w:p " not in z.read("word/document.xml")
    root = g.project(tmp_path)
    code, resp = g.intake(root, "Empty", [empty], capsys, tmp_path)
    assert code == 9
    (f,) = [f for f in resp["findings"] if f["subject"] == "src1:main_part"]
    assert "has no paragraphs" in f["message"]
    assert f["location"]["part"] == "word/document.xml"
