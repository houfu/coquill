"""WP-H: ``author propose`` and ``author decide`` end to end through the CLI
(package G's intake and extract), on the spike 1 consulting agreements."""

from __future__ import annotations

import json
import shutil

import pytest

from coquill_engine import cli
from coquill_engine.authoring import proposal as prop
from coquill_engine.schema._base import loads
from coquill_engine.schema.authoring import TagPlan, Workspace
from test_align_support import SPIKE1, SPIKE2

pytest.importorskip("lxml")


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("COQUILL_NOW", "2026-12-01T10:00:00Z")
    (tmp_path / "templates").mkdir()
    return tmp_path


def _run(capsys, project, *argv, body=None, name="body.yaml"):
    args = list(argv) + ["--project", str(project), "--json"]
    if body is not None:
        path = project / name
        path.write_text(body, encoding="utf-8")
        args += ["--in", str(path)]
    code = cli.main(args)
    out = json.loads(capsys.readouterr().out)
    return code, out


def _intake(capsys, project, files, pack="ca"):
    names = []
    for f in files:
        shutil.copy(f, project / f.name)
        names.append(f.name)
    lines = ["confirmed_by: Jane Tan", "sources:"]
    for n in names:
        lines.append(
            f"  {n}: {{origin: firm precedent, share_scope: private, "
            "reuse: {basis: own_form, quote: ours}}"
        )
    argv = ["author", "intake", pack]
    for n in names:
        argv += ["--source", str(project / n)]
    argv += ["--base", str(project / names[0])]
    return _run(
        capsys, project, *argv, body="\n".join(lines) + "\n!end\n", name="in.yaml"
    )


@pytest.mark.req("AUT-4", "AUT-11")
def test_propose_and_decide_through_the_cli(capsys, project):
    code, _ = _intake(capsys, project, SPIKE1)
    assert code == 0
    assert _run(capsys, project, "author", "extract", "author/ca")[0] == 0

    code, out = _run(capsys, project, "author", "propose", "author/ca", body="")
    assert code == 0, out
    report = out["payload"]
    assert report["stage"] == "S2"
    assert report["table"][0][:4] == ["Row", "Where", "Clause text", "Class"]
    assert "candidates.json" in report["files"]
    ws_dir = project / "authoring" / "ca"
    assert (ws_dir / "proposal.md").is_file()

    rows = (
        "turn: 1\nrows:\n  - {candidate: C002, class: variable, name: agreement_date}\n"
    )
    bad = rows + "  - {candidate: C003, class: variable, decision: accept}\n!end\n"
    code, out = _run(capsys, project, "author", "propose", "author/ca", body=bad)
    assert code == 4
    assert [ln["status"] for ln in out["lines"]] == ["accepted", "rejected"]
    code, again = _run(capsys, project, "author", "propose", "author/ca", body=bad)
    assert code == 4 and again["replayed"] is True

    code, out = _run(
        capsys,
        project,
        "author",
        "decide",
        "author/ca",
        "--check",
        body="turn: 2\nby: Jane Tan\ndecisions:\n  all: accept\n!end\n",
    )
    assert code == 13
    assert out["error"]["code"] == "E_GATE1"
    assert out["error"]["details"]["gaps"]
    assert not (ws_dir / "plan.json").exists()

    table = prop.load_table(ws_dir)
    lines = ["turn: 3", "by: Jane Tan", "decisions:"]
    for r in table.rows:
        if prop.basis_of(r) == "diff" and r.id != "R023":
            lines.append(
                f"  {r.id}: {{action: accept, class: variable, name: v_{r.id.lower()}, "
                "answers: {Q1: none, Q3: no, Q4: as shown, Q5: only this one, "
                "Q6: always asked}}"
            )
        else:
            lines.append(f"  {r.id}: reject")
    lines += [
        "add:",
        "  - where: {paragraph: src1/body/0012, span: [4, 14]}",
        "    text: Consultant",
        "    class: variable",
        "    name: consultant_role",
        "    answers: {Q4: the word only, Q5: only this one, Q6: always asked}",
    ]
    code, out = _run(
        capsys,
        project,
        "author",
        "decide",
        "author/ca",
        "--check",
        body="\n".join(lines) + "\n!end\n",
    )
    assert code == 0, out["error"]
    assert "plan.json" in out["payload"]["files"]
    n_rows = len(prop.load_table(ws_dir).rows)
    assert (
        f"author-added rows: 1 of {n_rows} (4% miss rate)" in out["payload"]["summary"]
    )
    plan = loads(TagPlan, (ws_dir / "plan.json").read_text(encoding="utf-8"))
    assert plan.entries and {e.op for e in plan.entries} == {"wrap_variable"}
    rec = loads(Workspace, (ws_dir / "workspace.json").read_text(encoding="utf-8"))
    assert rec.stages["S3"].status == "done"

    _verify_plan_refuses_forgeries(project, ws_dir)

    # a decision after the pass withdraws the plan until Gate 1 runs again
    code, out = _run(
        capsys,
        project,
        "author",
        "decide",
        "author/ca",
        body="turn: 4\nby: Jane Tan\ndecisions:\n  R002: reject\n!end\n",
    )
    assert code == 0
    rec = loads(Workspace, (ws_dir / "workspace.json").read_text(encoding="utf-8"))
    assert rec.stages["S3"].status == "pending"
    assert not (ws_dir / "plan.json").exists()


@pytest.mark.req("AUT-11")
def test_different_forms_stop_propose_with_a_report(capsys, project):
    """Hard rule 6 through the CLI: an NDA with a consulting agreement."""
    code, _ = _intake(capsys, project, [SPIKE2[0], SPIKE1[0]], pack="mixed")
    assert code == 0
    assert _run(capsys, project, "author", "extract", "author/mixed")[0] == 0
    code, out = _run(capsys, project, "author", "propose", "author/mixed", body="")
    assert code == 9
    assert out["error"]["code"] == "E_REFUSED_DOCUMENT"
    assert out["error"]["details"]["findings"][0]["code"] == "SRC009"
    ws_dir = project / "authoring" / "mixed"
    assert not (ws_dir / "candidates.json").exists()
    rec = loads(Workspace, (ws_dir / "workspace.json").read_text(encoding="utf-8"))
    assert rec.stages["S2"].status == "blocked"


def _verify_plan_refuses_forgeries(project, ws_dir):
    """Finding 2: plan.json is bound to the Gate 1 decisions. Invented
    wording with a forged origin, an appended removal, or edited decisions
    are refused, naming the first differing entry."""
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.errors import Gate1Blocked
    from coquill_engine.paths import discover

    def handle():
        return wsmod.handle(discover(str(project)), "author/ca")

    rec = handle().record
    plan_path = ws_dir / "plan.json"
    assert rec.stages["S3"].inputs_sha256 == prop.file_sha256(plan_path)
    prop.verify_plan(handle())  # the plan as Gate 1 wrote it passes
    original = plan_path.read_bytes()
    data = json.loads(original)

    forged = json.loads(original)
    forged["entries"][0][
        "tag"
    ] = "{{ supplier_name }} (acting solely as agent and without liability)"
    forged["entries"][0]["wording_origin"] = "author"
    variants = [forged]
    appended = json.loads(original)
    appended["entries"].append(
        {
            **data["entries"][-1],
            "op": "remove_scaffolding",
            "tag": "",
            "block": "p",
            "end_paragraph_id": data["entries"][-1]["paragraph_id"],
        }
    )
    variants.append(appended)
    for k, bad in enumerate(variants):
        text = json.dumps(bad, ensure_ascii=False, indent=1) + "\n"
        plan_path.write_text(text, encoding="utf-8")
        with pytest.raises(Gate1Blocked):  # hash differs
            prop.verify_plan(handle())
        # even with the recorded hash forged to match, the recomputed plan wins
        record = json.loads((ws_dir / "workspace.json").read_text(encoding="utf-8"))
        record["stages"]["S3"]["inputs_sha256"] = prop.file_sha256(plan_path)
        for e in record["events"]:
            if e["data"].get("plan_sha256"):
                e["data"]["plan_sha256"] = prop.file_sha256(plan_path)
        saved = (ws_dir / "workspace.json").read_bytes()
        (ws_dir / "workspace.json").write_text(json.dumps(record), encoding="utf-8")
        with pytest.raises(Gate1Blocked) as err:
            prop.verify_plan(handle())
        assert "differs from the decisions" in err.value.message
        assert ["entry 1 (row", f"entry {len(data['entries']) + 1} (row"][k] in (
            err.value.message
        )
        (ws_dir / "workspace.json").write_bytes(saved)
    plan_path.write_bytes(original)
    table = ws_dir / "proposal.json"
    before = table.read_bytes()
    table.write_bytes(before.replace(b'"reject"', b'"accept"', 1))
    with pytest.raises(Gate1Blocked, match="proposal.json changed"):
        prop.verify_plan(handle())
    table.write_bytes(before)
    prop.verify_plan(handle())
