"""Second review, authoring findings (RA1 to RA5), through the real CLI.

Input documents are built in code. Each case pins the rule on its wrong side
and has a twin on the accept side. Results are read from the workspace files
(`plan.json`, `build/template.docx`) and from the frozen pack with lxml.
"""

from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path

import pytest

from oracle_author import (
    QA,
    Cli,
    decide_all,
    fill,
    frozen_texts,
    is_ready,
    paras,
    stage,
)

WNS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
CT = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/{main}" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    "</Types>"
)
RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/{main}"/>'
    "</Relationships>"
)
FREEZE = "turn: 9\nby: Vera Verifier\n!end\n"


def esc(t: str) -> str:
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def mkdocx(path: Path, paragraphs: list[str], main: str = "document.xml") -> Path:
    body = "".join(
        f'<w:p><w:r><w:t xml:space="preserve">{esc(t)}</w:t></w:r></w:p>'
        for t in paragraphs
    )
    doc = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{WNS}"><w:body>{body}<w:sectPr/></w:body></w:document>'
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CT.replace("{main}", main))
        z.writestr("_rels/.rels", RELS.replace("{main}", main))
        z.writestr(f"word/{main}", doc)
    return path


def workspace(base: Path, name: str, paragraphs: list[str], main="document.xml"):
    d = Path(base) / name
    d.mkdir(parents=True)
    src = mkdocx(d / "form.docx", paragraphs, main)
    root = d / "proj"
    root.mkdir()
    cli = Cli(root)
    body = (
        "turn: 1\nconfirmed_by: Vera Verifier\nsources:\n"
        '  form.docx: {origin: "fictitious form", share_scope: firm, '
        'reuse: {basis: firm_form, quote: "our own form"}}\n!end\n'
    )
    rc, out = cli(
        "author", "intake", "t", "--source", str(src), "--base", str(src), body=body
    )
    return root, cli, rc, out


def ready_workspace(base, name, paragraphs):
    root, cli, rc, out = workspace(base, name, paragraphs)
    assert rc == 0, out[:500]
    assert cli("author", "extract", "author/t")[0] == 0
    assert cli("author", "propose", "author/t")[0] == 0
    return root, cli


def add_row(text, span, para, cls, name, extra="", q5="definition only"):
    ans = QA.replace("Q5: definition only", f"Q5: {json.dumps(q5)}")
    return (
        f"  - {{where: {{paragraph: src1/body/{para:04d}, span: [{span[0]}, {span[1]}]}}, "
        f"text: {json.dumps(text)}, class: {cls}, name: {name}, {extra}{ans}}}\n"
    )


def gate1(root, cli, add: str, default="reject"):
    """Gate 1 with every proposed row rejected and `add` as the only decision."""
    tbl = json.loads((root / "authoring/t/proposal.json").read_text("utf-8"))
    rows = "".join(f"  {r['id']}: {default}\n" for r in tbl["rows"])
    body = "turn: 3\nby: Vera Verifier\n"
    body += f"decisions:\n{rows}" if rows else ""
    body += "add:\n" + add if add else ""
    return cli("author", "decide", "author/t", "--check", body=body + "!end\n")


def plan_entries(root) -> list[dict]:
    p = root / "authoring/t/plan.json"
    if not p.exists():
        return []
    return json.loads(p.read_text("utf-8")).get("entries") or []


def built(root) -> list[str]:
    return paras(root / "authoring/t/build/template.docx")


def to_ready(cli, fields_overlay: str, answers: str):
    overlay = (
        "turn: 5\noverlay:\n  coquill: 3\n  meta: {display_name: Services, category: legal}\n"
        f"  fields:\n{fields_overlay}by: Vera Verifier\n!end\n"
    )
    out = {}
    for s, body in (
        ("enrich", overlay),
        ("prove", f"turn: 6\nsrc1:\n{answers}!end\n"),
        ("freeze", FREEZE),
    ):
        rc, text = stage(cli, "t", s, body, version=(s == "freeze"))
        out[s] = (rc, text)
        if rc:
            break
    return out


def err(out: str) -> str:
    return " | ".join(
        l[:240]
        for l in out.splitlines()
        if l.startswith(("error", "summary: UNEXP", "gaps"))
    )


# ----------------------------------------------------------------------- RA1

SUPPLY = [
    "SERVICES AGREEMENT",
    "The Supplier shall deliver the goods promptly and with care to the Buyer.",
    "The Buyer shall pay.",
]
PROMPTLY = (37, 45)


def delay_option(true: str, false: str) -> str:
    w = f"{{'true': {json.dumps(true)}, 'false': {json.dumps(false)}}}"
    return add_row(
        "promptly",
        PROMPTLY,
        1,
        "option",
        "allow_delay",
        f"wording: {w}, wording_origin: author, ",
    )


def ra1_to_s4(tmp_path, name, true, false):
    root, cli = ready_workspace(tmp_path, name, SUPPLY)
    rc, out = gate1(root, cli, delay_option(true, false))
    return root, cli, rc, out


def cond_branches(text: str) -> tuple[str, str] | None:
    m = re.search(r"\{% if allow_delay %\}(.*?)\{% else %\}(.*?)\{% endif %\}", text)
    return (m.group(1), m.group(2)) if m else None


@pytest.mark.xfail(
    strict=True,
    reason="RA1: an empty `true` beside a non-empty `false` is replaced by the base words, so both branches print them",
)
@pytest.mark.req("AUT-4", "AUT-7")
def test_ra1_an_empty_true_branch_prints_nothing_when_true(tmp_path):
    """RA1 {'true': '', 'false': 'promptly'}: yes prints "...the goods and with care..." (no promptly, no double space), no prints "promptly"."""
    root, cli, rc, out = ra1_to_s4(tmp_path, "ra1", "", "promptly")
    assert rc == 0, err(out)
    assert cli("author", "tag", "author/t")[0] == 0
    done = to_ready(
        cli, "    allow_delay: {label: Allow delay}\n", "  allow_delay: 'no'\n"
    )
    assert done.get("freeze", (1, ""))[0] == 0, {k: err(v[1]) for k, v in done.items()}
    for ans, expect in (("yes", True), ("no", False)):
        rc, out, docx = fill(
            cli, root, "t", f"allow_delay: {ans}\n", name=f"{ans}.yaml"
        )
        assert rc == 0 and docx is not None, out[:400]
        line = next(p for p in paras(docx) if p.startswith("The Supplier shall"))
        if expect:
            assert (
                line
                == "The Supplier shall deliver the goods and with care to the Buyer."
            )
        else:
            assert "promptly and with care" in line


@pytest.mark.xfail(
    strict=True,
    reason="RA1: `true` '' with a different `false` still prints the base words when true",
)
@pytest.mark.req("AUT-4", "AUT-7")
def test_ra1_an_empty_true_branch_with_other_false_words(tmp_path):
    """RA1 {'true': '', 'false': 'without undue delay'}: yes prints nothing there, no prints "without undue delay"."""
    root, cli, rc, out = ra1_to_s4(tmp_path, "ra1b", "", "without undue delay")
    assert rc == 0, err(out)
    assert cli("author", "tag", "author/t")[0] == 0
    para = next(p for p in built(root) if p.startswith("The Supplier shall"))
    branches = cond_branches(para)
    assert branches is not None, para
    assert branches == ("", "without undue delay"), branches


@pytest.mark.xfail(
    strict=True,
    reason="RA1: a wording whose two branches come out equal passes Gate 1",
)
@pytest.mark.req("AUT-4", "AUT-5")
def test_ra1_equal_branches_are_refused_at_gate_1(tmp_path):
    """RA1 A wording whose two branches come out equal is refused at Gate 1."""
    root, cli, rc, out = ra1_to_s4(tmp_path, "ra1c", "promptly", "promptly")
    assert rc == 13, "Gate 1 passed a wording whose branches print the same words"
    assert not plan_entries(root)


@pytest.mark.req("AUT-4", "AUT-7")
@pytest.mark.parametrize(
    "true,false", [("", ""), ("promptly", "")], ids=["empty-empty", "words-empty"]
)
def test_ra1_twin_the_existing_meaning_reaches_ready(tmp_path, true, false):
    """RA1 twin: {'true': '', 'false': ''} and {'true': 'promptly', 'false': ''} reach ready; true prints the base words, false nothing."""
    root, cli, rc, out = ra1_to_s4(tmp_path, f"ra1t{len(true)}", true, false)
    assert rc == 0, err(out)
    assert cli("author", "tag", "author/t")[0] == 0
    done = to_ready(
        cli, "    allow_delay: {label: Allow delay}\n", "  allow_delay: 'yes'\n"
    )
    assert done.get("freeze", (1, ""))[0] == 0, {k: err(v[1]) for k, v in done.items()}
    assert is_ready(root)
    rc, out, docx = fill(cli, root, "t", "allow_delay: 'no'\n")
    assert rc == 0 and docx is not None
    line = next(p for p in paras(docx) if p.startswith("The Supplier shall"))
    assert "promptly" not in line


# ----------------------------------------------------------------------- RA2

ACME_ISM = [
    "SERVICES AGREEMENT",
    "This agreement is made between Acme and the Supplier.",
    "Acme shall pay the fee. The Acmeist movement is unrelated.",
]
ACME_SPAN = (31, 35)


def acme_to_tag(tmp_path, name, paragraphs, q5="every occurrence"):
    root, cli = ready_workspace(tmp_path, name, paragraphs)
    row = add_row("Acme", ACME_SPAN, 1, "variable", "client_name", "type: text, ", q5)
    rc, out = gate1(root, cli, row)
    assert rc == 0, err(out)
    assert cli("author", "tag", "author/t")[0] == 0
    return root, cli


@pytest.mark.xfail(
    strict=True,
    reason="RA2: occurrences are found by substring, so 'Acme' is wrapped inside 'Acmeist'",
)
@pytest.mark.req("AUT-4", "AUT-7")
def test_ra2_an_occurrence_inside_a_longer_word_is_left_alone(tmp_path):
    """RA2 Literal "Acme" with the every-occurrence answer: no plan entry inside "Acmeist", and the template still reads "Acmeist"."""
    root, cli = acme_to_tag(tmp_path, "ra2", ACME_ISM)
    text = "\n".join(built(root))
    assert "Acmeist" in text, text
    assert "{{ client_name }}ist" not in text
    wrapped = [e for e in plan_entries(root) if e.get("op") == "wrap_variable"]
    para2 = "Acme shall pay the fee. The Acmeist movement is unrelated."
    assert all(
        not (
            e["paragraph_id"].endswith("0002")
            and e["span"][0] >= para2.index("Acmeist")
        )
        for e in wrapped
    ), wrapped


@pytest.mark.req("AUT-4", "AUT-7")
def test_ra2_twin_occurrences_beside_punctuation_are_wrapped(tmp_path):
    """RA2 twin: "Acme" beside punctuation ("Acme," "(Acme)" "Acme's") is an occurrence."""
    paragraphs = [
        "SERVICES AGREEMENT",
        "This agreement is made between Acme and the Supplier.",
        "Acme, (Acme) and Acme's duties survive.",
    ]
    root, cli = acme_to_tag(tmp_path, "ra2t", paragraphs)
    text = "\n".join(built(root))
    for form in ("{{ client_name }},", "({{ client_name }})", "{{ client_name }}'s"):
        assert form in text, text


# ----------------------------------------------------------------------- RA3

THREE_ACME = [
    "SERVICES AGREEMENT",
    "This agreement is made between Acme and the Supplier.",
    "Acme shall pay the fee. Acme may audit.",
]


def q5_gate(tmp_path, name, q5):
    root, cli = ready_workspace(tmp_path, name, THREE_ACME)
    row = add_row("Acme", ACME_SPAN, 1, "variable", "client_name", "type: text, ", q5)
    rc, out = gate1(root, cli, row)
    return root, cli, rc, out


@pytest.mark.xfail(
    strict=True,
    reason="RA3: a negated or qualified Q5 answer containing 'all' is read as 'every'",
)
@pytest.mark.req("AUT-4", "AUT-5")
@pytest.mark.parametrize(
    "answer",
    [
        "not all of them, just the parties clause",
        "this one, not all",
        "all except the heading",
    ],
)
def test_ra3_an_open_q5_answer_is_a_gate_1_gap(tmp_path, answer):
    """RA3 An answer of "not all of them, just the parties clause", "this one, not all" or "all except the heading" is a Gate 1 gap (exit 13) and writes no plan."""
    root, cli, rc, out = q5_gate(tmp_path, "ra3", answer)
    assert rc == 13, f"Gate 1 accepted {answer!r}: {err(out)}"
    assert not plan_entries(root), "a plan was written"


@pytest.mark.req("AUT-4", "AUT-7")
def test_ra3_twin_every_wraps_all_occurrences(tmp_path):
    """RA3 twin: the documented "every occurrence" answer yields one plan entry per occurrence (three)."""
    root, cli, rc, out = q5_gate(tmp_path, "ra3e", "every occurrence")
    assert rc == 0, err(out)
    wrapped = [e for e in plan_entries(root) if e.get("op") == "wrap_variable"]
    assert len(wrapped) == 3, wrapped


@pytest.mark.req("AUT-4", "AUT-7")
def test_ra3_twin_only_this_one_wraps_one_occurrence(tmp_path):
    """RA3 twin: the documented "only this one" answer yields exactly one plan entry."""
    root, cli, rc, out = q5_gate(tmp_path, "ra3o", "only this one")
    assert rc == 0, err(out)
    wrapped = [e for e in plan_entries(root) if e.get("op") == "wrap_variable"]
    assert len(wrapped) == 1, wrapped


# ----------------------------------------------------------------------- RA4

CLIENT_DOC = [
    "SERVICES AGREEMENT",
    "This agreement is made with Merlion Robotics Pte Ltd of Singapore.",
    "Account 003-918274-5 receives the fee.",
]
BRACKETS = [
    "SERVICES AGREEMENT",
    "This agreement is made with [insert name of Client] of Singapore.",
    "Notices go to [insert address of Client].",
]


@pytest.mark.xfail(
    strict=True,
    reason="RA4: a precedent with no rows at all passes Gate 1 and reaches a pack holding the client's name",
)
@pytest.mark.req("AUT-4", "AUT-9")
def test_ra4_a_precedent_with_no_rows_fails_gate_1(tmp_path):
    """RA4 A precedent with no rows at all (`author decide --check` with no body): Gate 1 fails (exit 13), nothing accepted as varying, no plan."""
    root, cli = ready_workspace(tmp_path, "ra4z", CLIENT_DOC)
    rc, out = cli("author", "decide", "author/t", "--check")
    assert rc == 13, out[:400]
    assert re.search(
        r"(nothing|no row|none).{0,80}accepted|accepted.{0,60}(nothing|none)", out, re.I
    ), out[:500]
    assert not plan_entries(root)


@pytest.mark.xfail(
    strict=True,
    reason="RA4: a precedent whose every row is rejected passes Gate 1",
)
@pytest.mark.req("AUT-4", "AUT-9")
def test_ra4_a_precedent_with_every_row_rejected_fails_gate_1(tmp_path):
    """RA4 A precedent with every row rejected: Gate 1 fails (exit 13) and no plan is written."""
    root, cli = ready_workspace(tmp_path, "ra4r", BRACKETS)
    rc, out = decide_all(root, cli, "t", {}, "reject")
    assert rc == 13, out[:400]
    assert re.search(
        r"(nothing|no row|none).{0,80}accepted|accepted.{0,60}(nothing|none)", out, re.I
    ), out[:500]
    assert not plan_entries(root)


@pytest.mark.req("AUT-4", "AUT-9")
def test_ra4_twin_one_accepted_variable_reaches_ready(tmp_path):
    """RA4 twin: a precedent with one accepted variable and the rest rejected reaches ready."""
    root, cli = ready_workspace(tmp_path, "ra4t", BRACKETS)
    tbl = json.loads((root / "authoring/t/proposal.json").read_text("utf-8"))
    row = next(r for r in tbl["rows"] if "name of Client" in (r.get("quote") or ""))
    special = {
        row[
            "id"
        ]: f"{{action: accept, class: variable, name: client_name, type: text, {QA}}}"
    }
    rc, out = decide_all(root, cli, "t", special, "reject")
    assert rc == 0, err(out)
    assert cli("author", "tag", "author/t")[0] == 0
    done = to_ready(
        cli, "    client_name: {label: Client}\n", "  client_name: Acme Pte Ltd\n"
    )
    assert done.get("freeze", (1, ""))[0] == 0, {k: err(v[1]) for k, v in done.items()}
    assert is_ready(root)


# ----------------------------------------------------------------------- RA5


@pytest.mark.xfail(
    strict=True,
    reason="RA5: a main part named word/document2.xml is read as 0 paragraphs and S0 passes",
)
@pytest.mark.req("AUT-1", "AUT-6")
def test_ra5_a_main_part_other_than_document_xml_is_refused_at_s0(tmp_path):
    """RA5 A .docx whose main part is word/document2.xml: `author intake` refuses at S0 (exit 9) with a located reason."""
    root, cli, rc, out = workspace(tmp_path, "ra5", CLIENT_DOC, main="document2.xml")
    assert rc == 9, out[:500]
    assert "document2.xml" in out or "main" in out.lower(), out[:500]


@pytest.mark.req("AUT-1", "AUT-6")
def test_ra5_twin_the_same_content_at_document_xml_passes_s0(tmp_path):
    """RA5 twin: the same content at word/document.xml passes S0 with its paragraph count."""
    root, cli, rc, out = workspace(tmp_path, "ra5t", CLIENT_DOC)
    assert rc == 0, out[:500]
    cen = json.loads((root / "authoring/t/census.json").read_text("utf-8"))
    assert cen, "no census was written"
    rc, out = cli("author", "extract", "author/t")
    assert rc == 0
    ext = next((root / "authoring/t/extract").glob("src1.json")).read_text("utf-8")
    assert "Merlion Robotics Pte Ltd" in ext
