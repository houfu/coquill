"""AUT-13 (code only): the redline is the plan as tracked changes plus one
comment per row; CoQuill's accept gives the template; comments never carry a
source value. Whether Word opens the redline without repair and whether
Word's own Accept All agrees is the owner's product check 10, not tested here."""

from __future__ import annotations

import hashlib
import json
import shutil
import zipfile
from pathlib import Path

import pytest

from coquill_engine.authoring import invariant, redline, tagger
from coquill_engine.errors import InvariantFailed, StateConflict
from coquill_engine.schema._base import from_jsonable
from coquill_engine.schema.authoring import PlanEntry, TagPlan
from coquill_engine.word import ox

S2 = Path(__file__).resolve().parents[1] / "corpus" / "spike2"
P1 = S2 / "precedents" / "p1_helios_grid_baker_finch_signed_2026-04.docx"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


@pytest.fixture(autouse=True)
def _now(monkeypatch):
    monkeypatch.setenv("COQUILL_NOW", "2026-12-01T09:00:00Z")


def plan() -> TagPlan:
    return from_jsonable(
        TagPlan, json.loads((S2 / "plan/tag_plan.v4.json").read_text())
    )


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def same_document(a: Path, b: Path) -> None:
    """Text, per-character formatting and canonical XML of every story part."""
    pa, pb = ox.open_package(a), ox.open_package(b)
    assert tagger.story_parts(pa.names()) == tagger.story_parts(pb.names())
    for part in tagger.story_parts(pa.names()):
        ra, rb = pa.xml(part), pb.xml(part)
        xa, xb = tagger.paragraphs(ra), tagger.paragraphs(rb)
        assert [tagger.para_text(p) for p in xa] == [tagger.para_text(p) for p in xb]
        assert [tagger.signature(p) for p in xa] == [tagger.signature(p) for p in xb]
        assert ox.c14n(tagger.merge_split_runs(ra)) == ox.c14n(
            tagger.merge_split_runs(rb)
        )
    assert sorted(pa.names()) == sorted(pb.names())  # no stray (empty) .rels


@pytest.mark.req("AUT-13", "AUT-6")
def test_spike_plan_redline_passes_and_accepts_to_the_template(tmp_path):
    base = tmp_path / "base.docx"
    shutil.copy(P1, base)
    red = redline.make_redline(base, plan(), tmp_path / "build/redline.docx")
    assert sha(base) == sha(P1)
    report = invariant.check(base, red, plan())
    assert report.result == "PASS", [c for c in report.checks if c.status != "PASS"]
    tpl = tmp_path / "template.docx"
    tagger.apply_plan(base, plan(), tpl)
    acc = redline.accept(red, tmp_path / "accepted.docx", plan(), base=base)
    same_document(acc, tpl)
    with zipfile.ZipFile(acc) as z:
        names = z.namelist()
        assert not [n for n in names if "comments" in n]
        assert b"comments" not in z.read("word/_rels/document.xml.rels")
        assert b"w:ins " not in z.read("word/document.xml")


@pytest.mark.req("AUT-13")
def test_comments_one_per_row_by_coquill_and_no_source_value(tmp_path):
    red = redline.make_redline(P1, plan(), tmp_path / "redline.docx")
    with zipfile.ZipFile(red) as z:
        xml = z.read("word/comments.xml")
        doc = z.read("word/document.xml").decode()
    root = ox.parse_xml(xml)
    comments = root.findall(ox.q("w:comment"))
    rows = sorted({e.row_id for e in plan().entries})
    assert len(rows) == 13  # name-and-title rows each hold two entries
    assert len(comments) == len(rows)
    assert {c.get(ox.q("w:author")) for c in comments} == {"CoQuill"}
    texts = ["".join(c.itertext()) for c in comments]
    assert texts[0].startswith("CoQuill, plan row ")
    spike = json.loads((S2 / "plan/tag_plan.json").read_text())["entries"]
    values = set()
    for e in spike:
        values.update([e["literal"], e["p1_value"], e["p2_value"]])
    for v in sorted(values):
        for t in texts:
            assert v not in t, v
    for party in ("Helios", "Baker", "Northlake", "Calder"):
        assert party not in xml.decode()
    # each comment wraps exactly its del/ins pair
    assert doc.count("<w:commentRangeStart") == doc.count("<w:commentReference") == 13


@pytest.mark.req("AUT-13")
def test_accept_equals_apply_for_every_op(tmp_path):
    from test_tagger import ops_base, ops_plan

    base = ops_base(tmp_path)
    red = redline.make_redline(base, ops_plan(base), tmp_path / "redline.docx")
    report = invariant.check(base, red, ops_plan(base))
    assert report.result == "PASS", [c for c in report.checks if c.status != "PASS"]
    tpl = tmp_path / "template.docx"
    tagger.apply_plan(base, ops_plan(base), tpl)
    acc = redline.accept(red, tmp_path / "accepted.docx", ops_plan(base), base=base)
    same_document(acc, tpl)


@pytest.mark.req("AUT-13", "AUT-6")
def test_accept_refuses_other_authors_changes():
    with pytest.raises(StateConflict) as exc:
        redline.accept(
            S2 / "controls/nc3_tracked_other_author.docx",
            S2 / "never-written.docx",
            plan(),
        )
    assert exc.value.details["others"][0][2] == "J. Smith"
    assert not (S2 / "never-written.docx").exists()


@pytest.mark.req("AUT-13", "AUT-6")
def test_accept_reverifies_against_the_base(tmp_path):
    # nc4 holds an unplanned CoQuill change: accept itself works, the
    # invariant on the result fails.
    with pytest.raises(InvariantFailed) as exc:
        redline.accept(
            S2 / "controls/nc4_coquill_unplanned.docx",
            tmp_path / "t.docx",
            plan(),
            base=P1,
        )
    assert (
        "revert_text" in exc.value.details["failed"] or exc.value.details["unplanned"]
    )


@pytest.mark.req("AUT-6", "AUT-13")
def test_bookmark_swallowed_by_a_deletion_fails_accept_safety():
    # The spike's first tagger moved bookmarkStart into the deletion (d4).
    e = json.loads((S2 / "edge_d/d4_plan.json").read_text())["entries"][0]
    base = S2 / "edge_d/d4_p1_with_bookmark.docx"
    p = TagPlan(
        "src1",
        sha(base),
        [
            PlanEntry(
                "D08",
                "wrap_variable",
                "src1/body/0027",
                [e["start"], e["end"]],
                e["literal"],
                e["tag"],
                e["expected_paragraph_text"],
            )
        ],
    )
    report = invariant.check(base, S2 / "edge_d/d4_redline.docx", p)
    failed = {c.name for c in report.checks if c.status == "FAIL"}
    assert "accept_safety" in failed
    assert any(u.get("kind") == "bookmarkStart" for u in report.unplanned)


@pytest.mark.req("AUT-13")
def test_redline_is_deterministic(tmp_path):
    a = redline.make_redline(P1, plan(), tmp_path / "a.docx")
    b = redline.make_redline(P1, plan(), tmp_path / "b.docx")
    assert a.read_bytes() == b.read_bytes()


# --- the four commands, through the CLI ------------------------------------------------


@pytest.fixture
def no_gate1(monkeypatch):
    """These workspaces get a hand-written plan.json with no Gate 1 record
    (decisions, S3 events), which package H's verify_plan refuses; the Gate 1
    binding has its own tests below."""
    from coquill_engine.authoring import proposal

    monkeypatch.setattr(proposal, "verify_plan", lambda ws: None)


def _workspace(tmp_path: Path, plan_obj: TagPlan | None = None):
    from coquill_engine import paths as pathmod
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.schema._base import dumps
    from coquill_engine.schema.authoring import SourceRecord

    (tmp_path / "templates").mkdir()
    proj = pathmod.discover(str(tmp_path))
    ws = wsmod.create(proj, "nda", entry="S4", now="2026-12-01T09:00:00Z")
    (ws.dir / "sources").mkdir(parents=True)
    shutil.copy(P1, ws.dir / "sources/src1.docx")
    ws.record.sources.append(
        SourceRecord(
            "src1",
            "p1.docx",
            sha(P1),
            P1.stat().st_size,
            "2026-12-01T09:00:00Z",
            "base",
        )
    )
    (ws.dir / "plan.json").write_text(dumps(plan_obj or plan()), encoding="utf-8")
    wsmod.save(proj, ws)
    return proj, ws


def _cli(tmp_path, *args) -> tuple[int, dict]:
    import contextlib
    import io

    from coquill_engine import cli

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = cli.main(
            ["author", *args, "author/nda", "--project", str(tmp_path), "--json"]
        )
    return code, json.loads(buf.getvalue())


@pytest.mark.req("AUT-5", "AUT-6", "AUT-9", "AUT-13")
def test_commands_tag_verify_redline_accept(tmp_path, no_gate1):
    from coquill_engine.authoring import workspace as wsmod

    proj, ws = _workspace(tmp_path)
    code, out = _cli(tmp_path, "tag")
    assert code == 0, out
    assert (ws.dir / "build/template.docx").exists()
    report = json.loads((ws.dir / "build/invariant.json").read_text())
    assert report["result"] == "PASS"
    assert wsmod.load(proj, "author/nda").stages["S4"].status == "done"
    assert _cli(tmp_path, "verify")[0] == 0
    code, out = _cli(tmp_path, "redline")
    assert code == 0 and (ws.dir / "build/redline.docx").exists()
    code, out = _cli(tmp_path, "accept")
    assert code == 0, out
    assert sha(ws.dir / "sources/src1.docx") == sha(P1)  # AUT-9


@pytest.mark.req("AUT-5")
def test_command_tag_refusal_exits_13_and_blocks_s4(tmp_path, no_gate1):
    from coquill_engine.authoring import workspace as wsmod

    p = plan()
    p.entries[0].expected_paragraph_text = "something else"
    proj, ws = _workspace(tmp_path, p)
    code, out = _cli(tmp_path, "tag")
    assert code == 13
    assert "D01" in json.dumps(out) and "paragraph text changed" in json.dumps(out)
    st = wsmod.load(proj, "author/nda").stages["S4"]
    assert st.status == "blocked" and "D01" in st.note


@pytest.mark.req("AUT-6", "AUT-13")
def test_command_accept_of_an_edited_redline_fails(tmp_path, no_gate1):
    proj, ws = _workspace(tmp_path)
    shutil.copy(S2 / "controls/nc1_untracked_word.docx", tmp_path / "edited.docx")
    code, out = _cli(tmp_path, "accept", "--redline", str(tmp_path / "edited.docx"))
    assert code == 13
    assert "revert_text" in json.dumps(out)
    assert not (ws.dir / "build/template.docx").exists()


@pytest.mark.req("AUT-6")
def test_command_failure_text_names_the_location(tmp_path, no_gate1):
    import contextlib
    import io

    from coquill_engine import cli

    _workspace(tmp_path)
    shutil.copy(S2 / "controls/nc1_untracked_word.docx", tmp_path / "edited.docx")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = cli.main(
            [
                "author",
                "accept",
                "author/nda",
                "--redline",
                str(tmp_path / "edited.docx"),
                "--project",
                str(tmp_path),
            ]
        )
    text = buf.getvalue()
    assert code == 13
    assert "revert_text at src1/body/0060" in text
    line = [x for x in text.splitlines() if "revert_text at src1/body/0060" in x][0]
    assert "expected '…" in line and "serious" in line.split("found", 1)[1]
    assert "build/invariant.json" in text


@pytest.mark.req("AUT-6", "AUT-5")
def test_commands_refuse_a_plan_gate1_did_not_write(tmp_path):
    _workspace(tmp_path)
    for command in ("tag", "redline", "accept"):
        code, out = _cli(tmp_path, command)
        assert code == 13, command
        assert "not the plan Gate 1 wrote" in json.dumps(out), command


def _through_gate1(tmp_path):
    from test_end_to_end import QA, _row, decide, start

    form = Path(__file__).resolve().parent / "fixtures" / "bracketed_form.docx"
    root, cli = start(tmp_path, form, "services", "fictitious services form")
    from coquill_engine.authoring import proposal as prop

    table = prop.load_table(root / "authoring" / "services")
    rid = _row(table, "src1/body/0002", "[insert name of Supplier]")
    qa = QA % "definition only"
    decide(
        root,
        cli,
        "services",
        {rid: "{action: accept, class: variable, name: supplier_name, %s}" % qa},
        turn=2,
    )
    return root, cli, root / "authoring" / "services" / "plan.json"


def _tamper(plan_path: Path, fn) -> None:
    data = json.loads(plan_path.read_text(encoding="utf-8"))
    fn(data)
    plan_path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
    )


@pytest.mark.req("AUT-5", "AUT-6")
def test_forged_tag_with_author_wording_is_refused(tmp_path):
    root, cli, plan_path = _through_gate1(tmp_path)

    def forge(data):
        for e in data["entries"]:
            if e["tag"] == "{{ supplier_name }}":
                e["tag"] = (
                    "{{ supplier_name }} (acting solely as agent and without liability)"
                )
                e["wording_origin"] = "author"

    _tamper(plan_path, forge)
    for command in ("tag", "redline", "accept"):
        code, out = cli("author", command, "author/services")
        assert code == 13, command
        assert "not the plan Gate 1 wrote" in out["error"]["message"]
        assert "author decide" in out["error"]["hint"]
    assert not (plan_path.parent / "build/template.docx").exists()


@pytest.mark.req("AUT-5", "AUT-6")
def test_appended_scaffolding_removal_over_a_clause_is_refused(tmp_path):
    root, cli, plan_path = _through_gate1(tmp_path)
    from coquill_engine.authoring import tagger as T
    from coquill_engine.word import ox

    src = plan_path.parent / "sources" / "src1.docx"
    clause = T.para_text(T.paragraphs(ox.open_package(src).xml("word/document.xml"))[6])

    def append(data):
        data["entries"].append(
            {
                "row_id": "R999",
                "op": "remove_scaffolding",
                "paragraph_id": "src1/body/0006",
                "span": [0, len(clause)],
                "literal": clause,
                "tag": "",
                "expected_paragraph_text": clause,
                "block": "inline",
                "format_policy": "uniform",
                "wording_origin": None,
                "end_paragraph_id": None,
            }
        )

    _tamper(plan_path, append)
    code, out = cli("author", "tag", "author/services")
    assert code == 13 and "not the plan Gate 1 wrote" in out["error"]["message"]
    # the untampered plan from the same decisions tags cleanly
    root2, cli2, _p = _through_gate1(tmp_path / "again")
    code, out = cli2("author", "tag", "author/services")
    assert code == 0, out.get("error")
