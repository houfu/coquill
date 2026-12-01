"""WP-J: the S6 round trip on two precedents with a loop and conditions (the
verifier's spike 1 case). The plan comes through the real commands (intake,
extract, propose with the model's rows, decide --check, tag), so package H's
``verify_plan`` and the invariant binding are live.

The principle under test: the render from a source's answers equals that
source's text, paragraph by paragraph; only exact plan spans may differ.
"""

from __future__ import annotations

import contextlib
import io
import json
import shutil

import pytest

from test_prove_support import NOW, derive_answers

pytest.importorskip("lxml")

ALL_Q = {
    **{q: "answered" for q in ("Q1", "Q2", "Q3", "Q4", "Q6", "Q7", "Q8")},
    "Q5": "only this one",
}
ITEM = {"Site survey": "title", "3.1": "number"}


def _cli(root, *argv, body=None):
    from coquill_engine import cli, yamlio

    args = list(argv) + ["--project", str(root), "--json"]
    if body is not None:
        f = root.parent / f"body_{len(list(root.parent.glob('body_*')))}.yaml"
        f.write_text(
            body if isinstance(body, str) else yamlio.dump(body) + "!end\n",
            encoding="utf-8",
        )
        args += ["--in", str(f)]
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = cli.main(args)
    return code, json.loads(buf.getvalue())


@pytest.fixture(scope="module")
def spike1(tmp_path_factory):
    """(project root, workspace dir, answers per source) at S5 done."""
    import os

    from test_align_support import SPIKE1

    from coquill_engine.authoring import proposal as prop

    os.environ["COQUILL_NOW"] = NOW
    tmp = tmp_path_factory.mktemp("spike1")
    root = tmp / "proj"
    (root / "templates").mkdir(parents=True)
    for f in SPIKE1:
        shutil.copy2(f, tmp / f.name)
    srcs = [str(tmp / f.name) for f in SPIKE1]
    code, out = _cli(
        root,
        "author",
        "intake",
        "ca",
        "--source",
        srcs[0],
        "--source",
        srcs[1],
        "--base",
        srcs[0],
        body="confirmed_by: Pat Example\nsources:\n"
        + "".join(
            f"  {f.name}: {{origin: fictitious executed agreement, share_scope: "
            "private, reuse: {basis: own_form, quote: ours}}\n"
            for f in SPIKE1
        )
        + "!end\n",
    )
    assert code == 0, out
    assert _cli(root, "author", "extract", "author/ca")[0] == 0
    assert _cli(root, "author", "propose", "author/ca", body="")[0] == 0
    ws_dir = root / "authoring" / "ca"
    text = {p.id: p.text for p in prop.load_models(ws_dir)[0].paragraphs}

    def at(pid, value, name):
        a = text[pid].index(value)
        return pid, [a, a + len(value)], name

    model = [
        at("src1/body/0002", "12 January 2026", "agreement_date"),
        at(
            "src1/body/0020",
            "On-site assessment of the Tuas and Jurong warehouses",
            "milestones.description",
        ),
        at("src1/body/0021", "30 January 2026", "milestones.due_date"),
        at("src1/body/0053", "12 January 2026", "client_signature_date"),
        at("src1/body/0055", "13 January 2026", "consultant_signature_date"),
    ]
    code, out = _cli(
        root,
        "author",
        "propose",
        "author/ca",
        body={
            "turn": "1",
            "rows": [
                {
                    "where": {"paragraph": p, "span": [str(s[0]), str(s[1])]},
                    "class": "variable",
                    "name": n,
                }
                for p, s, n in model
            ],
        },
    )
    assert code == 0, out
    table = prop.load_table(ws_dir)
    paras = prop._para_index(prop.load_models(ws_dir)[:1])
    names = {(p, tuple(s)): n for p, s, n in model}
    decisions = {}
    for r in table.rows:
        pid = r.evidence[0].paragraph_id if r.evidence else None
        span = tuple(r.where.span or ())
        basis = prop.basis_of(r)
        if r.proposed_by == "model":
            name = names[(pid, span)]
        elif any(
            pid == p and s[0] <= span[0] and span[1] <= s[1] for p, s, _n in model
        ):
            decisions[r.id] = "reject"  # inside a wider model row
            continue
        elif basis == "repeat":
            decisions[r.id] = {
                "action": "accept",
                "class": "variable",
                "type": "list",
                "name": "milestones",
                "answers": ALL_Q,
            }
            continue
        elif basis == "presence":
            flag = (
                "include_bank_details"
                if "Bank" in r.quote
                else "include_ip_clause" if "INTELL" in r.quote.upper() else None
            )
            if flag is None:
                decisions[r.id] = "reject"
                continue
            first = [
                e.text
                for e in r.evidence
                if e.signal == "present" and e.source_id == "src1"
            ]
            decisions[r.id] = {
                "action": "accept",
                "class": "option",
                "name": flag,
                "answers": ALL_Q,
                "wording": {"true": first[0] if first else "", "false": ""},
            }
            continue
        elif basis == "diff" or (pid == "src1/body/0019" and span == (0, 3)):
            lit = prop._row_literal(r, paras)
            if lit in ITEM:
                name = "milestones." + ITEM[lit]
            else:
                inside = "src1/body/0019" <= pid <= "src1/body/0022"
                name = ("milestones." if inside else "") + "v_" + r.id.lower()
        else:
            decisions[r.id] = "reject"
            continue
        decisions[r.id] = {
            "action": "accept",
            "class": "variable",
            "name": name,
            "answers": ALL_Q,
        }
    code, out = _cli(
        root,
        "author",
        "decide",
        "author/ca",
        "--check",
        body={"turn": "2", "by": "Pat Example", "decisions": decisions},
    )
    assert code == 0, out.get("error")
    code, out = _cli(root, "author", "tag", "author/ca")
    assert code == 0, out.get("error")
    code, out = _cli(
        root,
        "author",
        "enrich",
        "author/ca",
        body="coquill: 3\nfields:\n  compensation_amount: {type: text}\n!end\n",
    )
    assert code == 0, out.get("error")
    template = ws_dir / "build" / "template.docx"
    answers = {
        sid: derive_answers(template, ws_dir / "sources" / f"{sid}.docx")
        for sid in ("src1", "src2")
    }
    assert len(answers["src1"]["milestones"]) == 3
    return root, ws_dir, answers


def _prove(root, answers):
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.authoring.prove import prove
    from coquill_engine.paths import discover

    ws = wsmod.handle(discover(str(root)), "author/ca")
    return prove(ws, answers, now=NOW)


def unexpected(report):
    return [
        (r.source_id, d)
        for r in report.results
        for d in r.deviations
        if d.label == "UNEXPECTED"
    ]


@pytest.mark.req("AUT-7")
def test_two_precedents_with_a_loop_reproduce_exactly(spike1, monkeypatch):
    monkeypatch.setenv("COQUILL_NOW", NOW)
    root, _ws, answers = spike1
    report, stage = _prove(root, answers)
    assert unexpected(report) == [], [d for _s, d in unexpected(report)][:3]
    assert stage.status == "done"


def _with(answers, sid, fn):
    out = json.loads(json.dumps(answers))
    fn(out[sid])
    return out


WRONG = {
    "second milestone title": lambda a: a["milestones"][1].update(title="Pricing"),
    "description": lambda a: a["milestones"][0].update(description="Site walk"),
    "due date": lambda a: a["milestones"][2].update(due_date="1 April 2026"),
    "dropped third milestone": lambda a: a["milestones"].pop(),
    "ip clause off": lambda a: a.update(include_ip_clause="no"),
    "agreement date": lambda a: a.update(agreement_date="13 January 2026"),
    "client name": lambda a: a.update(
        {
            k: v.replace("Pte. Ltd.", "Pte Ltd")
            for k, v in a.items()
            if isinstance(v, str) and "Pte. Ltd." in v
        }
    ),
}


@pytest.mark.req("AUT-7")
@pytest.mark.parametrize("case", sorted(WRONG))
def test_a_wrong_answer_is_unexpected(spike1, monkeypatch, case):
    """The verifier's wrong answers: each one makes the render differ from
    the source, and S6 blocks."""
    monkeypatch.setenv("COQUILL_NOW", NOW)
    root, _ws, answers = spike1
    report, stage = _prove(root, _with(answers, "src1", WRONG[case]))
    assert [s for s, _d in unexpected(report)] and all(
        s == "src1" for s, _d in unexpected(report)
    )
    assert stage.status == "blocked"


@pytest.mark.req("AUT-7")
def test_fixed_milestone_number_is_unexpected(tmp_path, spike1, monkeypatch):
    """A plan Gate 1 would never write (the number left as fixed loop text, so
    every item prints 3.1). verify_plan is stood in for this one test only,
    so the round trip is the guard under test."""
    from coquill_engine.authoring import invariant, proposal, tagger
    from coquill_engine.schema._base import dumps, loads
    from coquill_engine.schema.authoring import TagPlan

    monkeypatch.setenv("COQUILL_NOW", NOW)
    monkeypatch.setattr(proposal, "verify_plan", lambda ws: None)
    root, ws_dir, answers = spike1
    copy = tmp_path / "proj"
    shutil.copytree(root, copy)
    wsd = copy / "authoring" / "ca"
    plan = loads(TagPlan, (wsd / "plan.json").read_text("utf-8"))
    plan.entries = [e for e in plan.entries if e.tag != "{{ item.number }}"]
    (wsd / "plan.json").write_text(dumps(plan), encoding="utf-8")
    base = wsd / "sources" / "src1.docx"
    out = wsd / "build" / "template.docx"
    out.unlink()
    tagger.apply_plan(base, plan, out)
    rep = invariant.check(base, out, plan)
    assert rep.result == "PASS"
    (wsd / "build" / "invariant.json").write_text(dumps(rep), encoding="utf-8")
    fixed = {s: dict(a) for s, a in answers.items()}
    for a in fixed.values():
        a["milestones"] = [
            {k: v for k, v in m.items() if k != "number"} for m in a["milestones"]
        ]
    report, stage = _prove(copy, fixed)
    texts = [d.after for _s, d in unexpected(report)]
    assert "3.1 Vendor shortlist" in texts and "3.1 Final report" in texts
    assert stage.status == "blocked"


@pytest.mark.req("AUT-7")
def test_changed_wording_inside_a_condition_is_unexpected(
    tmp_path, spike1, monkeypatch
):
    """ "The Client shall own" -> "The Consultant shall own" inside the IP
    clause's {%p if %}. The invariant check would refuse the edit, so the
    recorded check is forged here to make the round trip the guard."""
    from coquill_engine.schema._base import dumps, loads
    from coquill_engine.schema.authoring import InvariantReport
    from test_prove_support import replace_in_part, sha

    monkeypatch.setenv("COQUILL_NOW", NOW)
    root, _ws, answers = spike1
    copy = tmp_path / "proj"
    shutil.copytree(root, copy)
    wsd = copy / "authoring" / "ca"
    tpl = wsd / "build" / "template.docx"
    replace_in_part(
        tpl, "word/document.xml", "The Client shall", "The Consultant shall"
    )
    path = wsd / "build" / "invariant.json"
    forged = loads(InvariantReport, path.read_text("utf-8"))
    forged.template_sha256 = sha(tpl)
    path.write_text(dumps(forged), encoding="utf-8")
    report, stage = _prove(copy, answers)
    assert any(
        "The Consultant shall" in (d.after or "") for _s, d in unexpected(report)
    )
    assert stage.status == "blocked"


@pytest.mark.req("AUT-7")
def test_every_precedent_needs_an_answer_set(spike1, monkeypatch):
    """A.5: a precedent with no answer set does not slip through."""
    from coquill_engine.errors import StateConflict

    monkeypatch.setenv("COQUILL_NOW", NOW)
    root, _ws, answers = spike1
    with pytest.raises(StateConflict) as exc:
        _prove(root, {"src1": answers["src1"]})
    assert "src2" in exc.value.message
