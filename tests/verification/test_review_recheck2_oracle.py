"""Second re-check (DESIGN section 26), RE1 to RE3, through the real CLI.

Documents are built in code; outputs are read back with zipfile.
"""

from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path

import pytest

from oracle_author import QA, Cli, fill as author_fill, is_ready, paras, stage
from oracle_docx import FN, FNREF, P, make_docx
from test_review_oracle import DRAFT, doc_paras, fill, outs, project

# ----------------------------------------------------------------------- RE1

RULE_BODY = [
    "Notice {{ notice_days }} days.{% if has_renewal %} Renewal notice "
    "{{ renewal_notice_days }} days.{% endif %} Cap {{ cap }}."
]


def rule_ov(severity: str, check: str) -> str:
    return (
        DRAFT
        + "fields:\n  notice_days: {type: number}\n  renewal_notice_days: {type: number}\n"
        + "  cap: {type: number, required: false}\n"
        + f'rules:\n  - id: notice_floor\n    check: "{check}"\n'
        + '    message: "Notice periods must be at least 30 days."\n'
        + f"    severity: {severity}\n"
    )


GATED = "has_renewal and renewal_notice_days >= 30"
NO_RENEWAL = "notice_days: 40\nhas_renewal: no\n"


@pytest.mark.xfail(
    strict=True,
    reason="RE1: a rule with a false leaf and an unknown leaf is decided false and fires",
)
@pytest.mark.req("ENG-3", "ENG-5")
def test_re1_an_error_rule_over_a_closed_value_is_not_evaluated(tmp_path):
    """RE1 `has_renewal and renewal_notice_days >= 30` (error), has_renewal no: `fill` exits 0 with the document rendered."""
    root = project(tmp_path, "re1", RULE_BODY, rule_ov("error", GATED))
    rc, out, err = fill(root, NO_RENEWAL)
    assert rc == 0, (rc, out[:500])
    assert outs(root)


@pytest.mark.xfail(
    strict=True,
    reason="RE1: the same rule at warning severity prints a rules warning",
)
@pytest.mark.req("ENG-3", "ENG-5")
def test_re1_the_same_rule_as_a_warning_prints_no_rules_warning(tmp_path):
    """RE1 the same rule at severity warning prints no rules warning."""
    root = project(tmp_path, "re1w", RULE_BODY, rule_ov("warning", GATED))
    rc, out, err = fill(root, NO_RENEWAL)
    assert rc == 0, out[:400]
    assert not [l for l in out.splitlines() if l.startswith("rules:")], out[:600]


@pytest.mark.xfail(
    strict=True,
    reason="RE1: the same rule at escalate severity asks for an acknowledgement",
)
@pytest.mark.req("ENG-3", "ENG-5")
def test_re1_the_same_rule_as_an_escalation_needs_no_ack(tmp_path):
    """RE1 the same rule at escalate needs no ack."""
    root = project(tmp_path, "re1e", RULE_BODY, rule_ov("escalate", GATED))
    rc, out, err = fill(root, NO_RENEWAL)
    assert rc == 0, (rc, out[:500])
    assert "ack" not in "\n".join(l for l in out.splitlines() if l.startswith("gaps"))


@pytest.mark.xfail(
    strict=True,
    reason="RE1: a rule reading a skipped optional is decided by its other leaf and fires",
)
@pytest.mark.req("ENG-3", "ENG-5")
def test_re1_a_rule_over_a_skipped_optional_is_not_evaluated(tmp_path):
    """RE1 `notice_days >= 30 and cap >= 30` with `cap` skipped and `notice_days: 14`: not evaluated, `fill` exits 0."""
    root = project(
        tmp_path, "re1s", RULE_BODY, rule_ov("error", "notice_days >= 30 and cap >= 30")
    )
    rc, out, err = fill(root, "notice_days: 14\nhas_renewal: no\n")
    assert rc == 0, (rc, out[:500])


@pytest.mark.req("ENG-3", "ENG-5")
def test_re1_twin_a_short_renewal_notice_fires_the_rule(tmp_path):
    """RE1 twin: with has_renewal yes and renewal_notice_days 10 the error rule fires (exit 3)."""
    root = project(tmp_path, "re1t", RULE_BODY, rule_ov("error", GATED))
    rc, out, err = fill(
        root, "notice_days: 40\nhas_renewal: yes\nrenewal_notice_days: 10\n"
    )
    assert rc == 3, (rc, out[:500])
    assert not outs(root)


@pytest.mark.req("ENG-3", "ENG-5")
def test_re1_twin_a_long_renewal_notice_passes(tmp_path):
    """RE1 twin: with has_renewal yes and renewal_notice_days 45 the rule passes."""
    root = project(tmp_path, "re1p", RULE_BODY, rule_ov("error", GATED))
    rc, out, err = fill(
        root, "notice_days: 40\nhas_renewal: yes\nrenewal_notice_days: 45\n"
    )
    assert rc == 0, (rc, out[:500])


# ------------------------------------------------------------ authoring parts

CLAUSE = "Time is of the essence."
FIELD = "    strict_time: {label: Strict time}\n"


def workspace(base: Path, name: str, sources: list[Path], kind="precedent"):
    d = Path(base) / name
    d.mkdir(parents=True)
    root = d / "proj"
    root.mkdir()
    cli = Cli(root)
    ent = "".join(
        f'  {s.name}: {{kind: {kind}, origin: "fictitious", share_scope: firm, '
        'reuse: {basis: firm_form, quote: "our own form"}}\n'
        for s in sources
    )
    body = f"turn: 1\nconfirmed_by: Vera Verifier\nsources:\n{ent}!end\n"
    args = ["author", "intake", "t"]
    for s in sources:
        args += ["--source", str(s)]
    args += ["--base", str(sources[0])]
    rc, out = cli(*args, body=body)
    assert rc == 0, out[:500]
    assert cli("author", "extract", "author/t")[0] == 0
    assert cli("author", "propose", "author/t")[0] == 0
    return root, cli


def option_row(story, para, text, true, false, name="strict_time"):
    return (
        f"  - {{where: {{paragraph: src1/{story}/{para:04d}, span: [0, {len(text)}]}}, "
        f"text: {json.dumps(text)}, class: option, name: {name}, wording: "
        f"{{'true': {json.dumps(true)}, 'false': {json.dumps(false)}}}, "
        f"wording_origin: author, {QA}}}\n"
    )


def gate1_add(root, cli, add="", decisions=None):
    tbl = json.loads((root / "authoring/t/proposal.json").read_text("utf-8"))
    decisions = decisions or {}
    rows = "".join(
        f"  {r['id']}: {decisions.get(r['id'], 'reject')}\n" for r in tbl["rows"]
    )
    body = "turn: 3\nby: Vera Verifier\n" + (f"decisions:\n{rows}" if rows else "")
    body += ("add:\n" + add) if add else ""
    return cli("author", "decide", "author/t", "--check", body=body + "!end\n")


def enrich(cli):
    overlay = (
        "turn: 5\noverlay:\n  coquill: 3\n  meta: {display_name: Services, category: legal}\n"
        f"  fields:\n{FIELD}by: Vera Verifier\n!end\n"
    )
    return stage(cli, "t", "enrich", overlay)


def prove(cli, answers: dict[str, str]):
    body = "turn: 6\n" + "".join(
        f"{s}:\n  strict_time: '{a}'\n" for s, a in answers.items()
    )
    return stage(cli, "t", "prove", body + "!end\n")


def freeze(cli):
    return stage(cli, "t", "freeze", "turn: 9\nby: Vera Verifier\n!end\n", version=True)


# ----------------------------------------------------------------------- RE2


@pytest.mark.xfail(
    strict=True,
    reason="RE2: a reworded clause in a precedent proves clean (KNOWN) instead of UNEXPECTED",
)
@pytest.mark.req("AUT-5", "AUT-7")
def test_re2_a_reworded_clause_in_a_precedent_is_unexpected(tmp_path):
    """RE2 option on the whole second paragraph with {'true': 'Time is critical.', 'false': ''} proved with `yes`: `author prove` exits 13 with an UNEXPECTED deviation."""
    d = tmp_path / "re2"
    d.mkdir()
    src = make_docx(
        d / "p.docx", P("AGREEMENT") + P(CLAUSE) + P("The Buyer shall pay.")
    )
    root, cli = workspace(tmp_path, "re2w", [src])
    rc, out = gate1_add(
        root, cli, option_row("body", 1, CLAUSE, "Time is critical.", "")
    )
    assert rc == 0, out[:500]
    assert cli("author", "tag", "author/t")[0] == 0
    assert enrich(cli)[0] == 0
    rc, out = prove(cli, {"src1": "yes"})
    assert rc == 13, (rc, out[:500])
    assert "UNEXPECTED" in out, out[:500]


# ----------------------------------------------------------------------- RE3


def footnote_xml(*texts: str) -> str:
    return FN + '<w:footnote w:id="1">' + "".join(P(t) for t in texts) + "</w:footnote>"


def footnote_doc(path: Path, *notes: str) -> Path:
    body = P("AGREEMENT") + P("The Buyer shall pay.").replace(
        "</w:p>", FNREF + "</w:p>"
    )
    return make_docx(path, body, footnotes=footnote_xml(*notes))


def footnote_paragraphs(docx: Path) -> int:
    with zipfile.ZipFile(docx) as z:
        x = z.read("word/footnotes.xml").decode()
    note = re.search(r'<w:footnote w:id="1">.*?</w:footnote>', x, re.S).group(0)
    return len(re.findall(r"<w:p[ >]", note))


@pytest.mark.xfail(
    strict=True,
    reason="RE3: removing the second paragraph of a footnote leaves an empty paragraph behind",
)
@pytest.mark.req("AUT-6", "AUT-7")
def test_re3_a_footnote_option_answered_no_leaves_one_paragraph(tmp_path):
    """RE3 footnote `See clause 2.` plus a second paragraph accepted as a default whole-paragraph option: after freeze, `fill` with the option answered no leaves the footnote with one paragraph."""
    d = tmp_path / "re3a"
    d.mkdir()
    src = footnote_doc(d / "p.docx", "See clause 2.", CLAUSE)
    root, cli = workspace(tmp_path, "re3aw", [src])
    rc, out = gate1_add(root, cli, option_row("footnotes", 3, CLAUSE, "", ""))
    assert rc == 0, out[:500]
    assert cli("author", "tag", "author/t")[0] == 0
    assert enrich(cli)[0] == 0
    assert prove(cli, {"src1": "yes"})[0] == 0
    rc, out = freeze(cli)
    assert rc == 0, out[:500]
    rc, out, docx = author_fill(cli, root, "t", "strict_time: 'no'\n", name="n.yaml")
    assert rc == 0 and docx is not None, out
    assert footnote_paragraphs(docx) == 1


@pytest.mark.xfail(
    strict=True,
    reason="RE3: Gate 1 refuses a presence block that is only the second paragraph of a footnote",
)
@pytest.mark.req("AUT-5", "AUT-7")
def test_re3_a_footnote_paragraph_present_in_one_precedent_only(tmp_path):
    """RE3 two precedents where the base's footnote has a second paragraph the other lacks, accepted as an option: Gate 1 passes, freeze ready, fills both ways."""
    d = tmp_path / "re3b"
    d.mkdir()
    a = footnote_doc(d / "a.docx", "See clause 2.", CLAUSE)
    b = footnote_doc(d / "b.docx", "See clause 2.")
    root, cli = workspace(tmp_path, "re3bw", [a, b])
    tbl = json.loads((root / "authoring/t/proposal.json").read_text("utf-8"))
    row = next(r for r in tbl["rows"] if "essence" in (r.get("quote") or ""))
    decision = (
        "{action: accept, class: option, name: strict_time, wording: "
        f"{{'true': '', 'false': ''}}, {QA}}}"
    )
    rc, out = gate1_add(root, cli, decisions={row["id"]: decision})
    assert rc == 0, out[:500]
    assert cli("author", "tag", "author/t")[0] == 0
    assert enrich(cli)[0] == 0
    assert prove(cli, {"src1": "yes", "src2": "no"})[0] == 0
    assert freeze(cli)[0] == 0
    assert is_ready(root)
    for ans in ("yes", "no"):
        rc, out, docx = author_fill(
            cli, root, "t", f"strict_time: '{ans}'\n", name=f"{ans}.yaml"
        )
        assert rc == 0 and docx is not None, out
        assert footnote_paragraphs(docx) == (2 if ans == "yes" else 1)
