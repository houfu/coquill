"""Re-check (DESIGN section 25), RD1 to RD9, through the real CLI.

Each case worked before the section 24 fixes and must work again. Documents
are built in code; outputs are read back with zipfile and ElementTree.
"""

from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path

import pytest

from oracle_author import Cli, fill as author_fill, is_ready, paras, stage
from oracle_cli import run, start
from test_review_authoring_oracle import CT, RELS, WNS, add_row
from test_review_last_oracle import (
    INTRO,
    VALUE,
    PR,
    empty_numbered,
    enrich_prove,
    filled_xml,
    freeze,
    gate1_tag,
    numbered_option,
)
from test_review_oracle import DRAFT, doc_paras, fill, outs, project

TIER_OPT = DRAFT + "fields:\n  tier: {required: false}\n"


def final_paras(root) -> list[str]:
    docs = outs(root)
    assert docs, "no document was written"
    return doc_paras(docs[0])


def field_entry(root, name: str) -> str:
    job, rc, out = start(root, "p", "!end\n")
    line = next(l for l in out.splitlines() if l.startswith("fields ("))
    return next(e for e in line.split(" | ") if name in e)


# ----------------------------------------------------------------------- RD1

TIER_BODY = [
    "Terms:{% if tier == 'gold' %} GOLD{% else %} OTHER{% endif %}"
    "{% if tier != '' %} Tier: {{ tier }}{% endif %}"
]


@pytest.mark.xfail(
    strict=True,
    reason="RD1: a `!= ''` beside `== 'gold'` turns the choice into text, so `Gold` prints OTHER",
)
@pytest.mark.req("ENG-3", "ENG-4")
def test_rd1_a_field_tested_with_gold_and_not_empty_is_a_choice(tmp_path):
    """RD1 `tier == 'gold'` beside `tier != ''`, tier optional: `tier` is a choice and the answer `Gold` prints GOLD."""
    root = project(tmp_path, "rd1", TIER_BODY, TIER_OPT)
    job, rc, out = start(root, "p", "!end\n")
    rc, out, err = run(root, ["explain", job, "tier"])
    assert "choices" in out, out[:400]
    rc, out, err = fill(root, "tier: Gold\n")
    assert rc == 0, out[:400]
    assert "GOLD" in final_paras(root)[0], final_paras(root)


ELIF_BODY = [
    "Terms:{% if tier == 'gold' %} GOLD{% elif tier == '' %} NONE{% else %} OTHER{% endif %}"
]


@pytest.mark.xfail(
    strict=True,
    reason="RD1: an `elif tier == ''` makes the field text, so `Gold` prints OTHER",
)
@pytest.mark.req("ENG-3", "ENG-4")
def test_rd1_an_elif_on_empty_keeps_the_choice(tmp_path):
    """RD1 with `{% elif tier == '' %}` in the chain, `Gold` prints GOLD."""
    root = project(tmp_path, "rd1e", ELIF_BODY, TIER_OPT)
    rc, out, err = fill(root, "tier: Gold\n")
    assert rc == 0, out[:400]
    assert "GOLD" in final_paras(root)[0], final_paras(root)


@pytest.mark.req("ENG-3", "ENG-4")
def test_rd1_a_skipped_tier_takes_the_empty_branch(tmp_path):
    """RD1 skipped `tier` takes the `''` branch of the elif chain."""
    root = project(tmp_path, "rd1s", ELIF_BODY, TIER_OPT)
    rc, out, err = fill(root, "")
    assert rc == 0, out[:400]
    assert "NONE" in final_paras(root)[0], final_paras(root)


RULE_OV = (
    TIER_OPT
    + "rules:\n  - id: tier_given\n    check: \"tier != ''\"\n"
    + '    message: "A tier was not given."\n    severity: warning\n'
)


@pytest.mark.xfail(
    strict=True,
    reason="RD1: an overlay rule `tier != ''` turns the template's choice into text",
)
@pytest.mark.req("ENG-3", "ENG-4")
def test_rd1_an_overlay_rule_on_empty_keeps_the_choice(tmp_path):
    """RD1 with an overlay rule `check: "tier != ''"` beside the template test, `Gold` prints GOLD."""
    body = ["Terms:{% if tier == 'gold' %} GOLD{% else %} OTHER{% endif %}"]
    root = project(tmp_path, "rd1r", body, RULE_OV)
    rc, out, err = fill(root, "tier: Gold\n")
    assert rc == 0, out[:400]
    assert "GOLD" in final_paras(root)[0], final_paras(root)


@pytest.mark.req("ENG-3", "ENG-4")
def test_rd1_twin_a_list_with_empty_and_a_word_derives_a_choice(tmp_path):
    """RD1 twin: `x in ['', 'gold']` derives a choice."""
    root = project(
        tmp_path, "rd1i", ["Level:{% if x in ['', 'gold'] %} IN{% endif %}"], DRAFT
    )
    assert "choice" in field_entry(root, "x")
    rc, out, err = fill(root, "x: gold\n")
    assert rc == 0, out[:400]
    assert "IN" in final_paras(root)[0]


# ----------------------------------------------------------------------- RD2


@pytest.mark.req("ENG-3", "ENG-4")
def test_rd2_a_truth_test_beside_not_empty_is_text(tmp_path):
    """RD2 `{% if x %}A{% endif %}` beside `{% if x != '' %}B: {{ x }}{% endif %}`: x is text; `hello` is accepted and prints A and `B: hello`."""
    body = ["Out:{% if x %} A{% endif %}{% if x != '' %} B: {{ x }}{% endif %}"]
    root = project(tmp_path, "rd2", body)
    assert "bool" not in field_entry(root, "x")
    rc, out, err = fill(root, "x: hello\n")
    assert rc == 0 and "rejected" not in out, out[:500]
    assert final_paras(root)[0] == "Out: A B: hello", final_paras(root)


# ----------------------------------------------------------------------- RD3

ISO_BODY = [
    "On {{ start_date }} and {{ end_date }}.",
    "{%p if start_date|iso == end_date %}",
    "SAME.",
    "{%p endif %}",
]


@pytest.mark.xfail(
    strict=True,
    reason="RD3: `x|iso == date_field` is refused as TPL027 although a date equals its ISO string",
)
@pytest.mark.req("ENG-4", "ENG-10")
def test_rd3_iso_against_a_date_field_is_allowed(tmp_path):
    """RD3 `{% if start_date|iso == end_date %}`, both 1 March 2026: lint has no TPL027 and SAME prints."""
    root = project(tmp_path, "rd3", ISO_BODY)
    rc, out, err = run(root, ["lint", "p"])
    assert "TPL027" not in out + err, out[:400]
    rc, out, err = fill(root, "start_date: 1 March 2026\nend_date: 1 March 2026\n")
    assert rc == 0, out[:400]
    assert "SAME." in final_paras(root)


@pytest.mark.req("ENG-4", "ENG-10")
def test_rd3_twin_a_year_text_against_a_number_field_is_still_tpl027(tmp_path):
    """RD3 twin: `signing_date|date('yyyy') == year` with `year` a number is still TPL027."""
    body = [
        "On {{ signing_date }} year {{ year }}.",
        "{%p if signing_date|date('yyyy') == year %}",
        "SAME YEAR.",
        "{%p endif %}",
    ]
    root = project(tmp_path, "rd3t", body, DRAFT + "fields:\n  year: {type: number}\n")
    rc, out, err = run(root, ["lint", "p"])
    assert "TPL027" in out + err, out[:400]


# ------------------------------------------------------- authoring workspace

W = 'xmlns:w="' + WNS + '"'


def mkdocx(path: Path, blocks: list[str]) -> Path:
    body = "".join(b if b.startswith("<w:") else PR(b) for b in blocks)
    doc = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f"<w:document {W}><w:body>{body}<w:sectPr/></w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CT.replace("{main}", "document.xml"))
        z.writestr("_rels/.rels", RELS.replace("{main}", "document.xml"))
        z.writestr("word/document.xml", doc)
    return path


def workspace(base: Path, name: str, blocks: list[str]):
    d = Path(base) / name
    d.mkdir(parents=True)
    src = mkdocx(d / "form.docx", blocks)
    root = d / "proj"
    root.mkdir()
    cli = Cli(root)
    body = (
        "turn: 1\nconfirmed_by: Vera Verifier\nsources:\n"
        '  form.docx: {origin: "fictitious", share_scope: firm, '
        'reuse: {basis: firm_form, quote: "our own form"}}\n!end\n'
    )
    rc, out = cli(
        "author", "intake", "t", "--source", str(src), "--base", str(src), body=body
    )
    assert rc == 0, out[:500]
    assert cli("author", "extract", "author/t")[0] == 0
    assert cli("author", "propose", "author/t")[0] == 0
    return root, cli


def client_workspace(tmp_path, name, extra_para: str | None):
    blocks = ["SERVICES AGREEMENT", INTRO, "The Buyer shall pay."]
    if extra_para is not None:
        blocks.append(extra_para)
    root, cli = workspace(tmp_path, name, blocks)
    k = INTRO.index(VALUE)
    add = add_row(
        VALUE,
        (k, k + len(VALUE)),
        1,
        "variable",
        "client_name",
        "type: text, ",
        "every occurrence",
    )
    gate1_tag(root, cli, add)
    enrich_prove(
        cli, "    client_name: {label: Client name}\n", f"  client_name: {VALUE}\n"
    )
    return root, cli


# ----------------------------------------------------------------------- RD4

FIELD_LINK = (
    '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r>'
    '<w:instrText xml:space="preserve"> HYPERLINK "https://www.merlion.example/terms" '
    '</w:instrText></w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r>'
    '<w:r><w:t>Terms</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
)


@pytest.mark.xfail(
    strict=True,
    reason="RD4: text inside a field instruction (w:instrText) is not searched for leaks",
)
@pytest.mark.req("AUT-9", "ENG-18")
def test_rd4_a_client_name_in_a_field_instruction_is_a_leak(tmp_path):
    """RD4 a HYPERLINK field instruction holding `merlion` left in the template: freeze refuses (exit 13)."""
    root, cli = client_workspace(tmp_path, "rd4", FIELD_LINK)
    rc, out = freeze(cli)
    assert rc == 13, out[:500]
    assert not is_ready(root)


# ----------------------------------------------------------------------- RD6


@pytest.mark.xfail(
    strict=True,
    reason="RD6: a non-zip `~$draft.docx` kept in the pack crashes freeze with E_INTERNAL",
)
@pytest.mark.req("AUT-9", "ENG-18")
def test_rd6_a_word_lock_file_in_the_pack_does_not_stop_freeze(tmp_path):
    """RD6 a Word lock file templates/<pack>/notes/~$draft.docx (not a zip): freeze does not crash and freezes ready."""
    root, cli = client_workspace(tmp_path, "rd6", None)
    notes = root / "templates" / "t" / "notes"
    notes.mkdir(parents=True)
    (notes / "~$draft.docx").write_bytes(b"\x05Vera Verifier" + b"\x00" * 40)
    rc, out = freeze(cli)
    assert "E_INTERNAL" not in out, out[:400]
    assert rc == 0, out[:500]
    assert is_ready(root)


# ----------------------------------------------------------------------- RD7

CELL = (
    "<w:tbl><w:tblPr/><w:tblGrid/><w:tr>"
    '<w:tc><w:tcPr/><w:p><w:r><w:t xml:space="preserve">Time is of the essence.</w:t></w:r></w:p></w:tc>'
    '<w:tc><w:tcPr/><w:p><w:r><w:t xml:space="preserve">Initials</w:t></w:r></w:p></w:tc>'
    "</w:tr></w:tbl>"
)
CLAUSE = "Time is of the essence."


def cell_option(tmp_path, name):
    root, cli = workspace(
        tmp_path, name, ["AGREEMENT", CELL, PR("The Buyer shall pay.")]
    )
    add = add_row(
        CLAUSE,
        (0, len(CLAUSE)),
        1,
        "option",
        "strict_time",
        "wording: {'true': '', 'false': 'Time is of the essence.'}, wording_origin: author, ",
    )
    gate1_tag(root, cli, add)
    return root, cli


@pytest.mark.xfail(
    strict=True,
    reason="RD7: an option on the sole paragraph of a table cell takes the block form and enrich refuses it (DOC007)",
)
@pytest.mark.req("AUT-6", "AUT-7")
def test_rd7_an_option_on_a_cells_only_paragraph_reaches_ready_and_fills(tmp_path):
    """RD7 option on the sole paragraph of a table cell with {true: '', false: words}: enrich lints without DOC007, prove and freeze pass, `yes` leaves an empty paragraph in the cell, `no` prints the clause."""
    root, cli = cell_option(tmp_path, "rd7")
    overlay = (
        "turn: 5\noverlay:\n  coquill: 3\n  meta: {display_name: Services, category: legal}\n"
        "  fields:\n    strict_time: {label: Strict time}\nby: Vera Verifier\n!end\n"
    )
    rc, out = stage(cli, "t", "enrich", overlay)
    assert rc == 0 and "DOC007" not in out, out[:500]
    assert (
        stage(cli, "t", "prove", "turn: 6\nsrc1:\n  strict_time: 'no'\n!end\n")[0] == 0
    )
    assert freeze(cli)[0] == 0
    rc, out, docx = author_fill(cli, root, "t", "strict_time: 'yes'\n", name="y.yaml")
    assert rc == 0 and docx is not None, out
    with zipfile.ZipFile(docx) as z:
        x = z.read("word/document.xml").decode()
    cell = re.search(r"<w:tc>.*?</w:tc>", x, re.S).group(0)
    assert "<w:p>" in cell or "<w:p " in cell, "the cell lost its paragraph"
    assert CLAUSE not in cell
    rc, out, docx = author_fill(cli, root, "t", "strict_time: 'no'\n", name="n.yaml")
    assert rc == 0 and CLAUSE in paras(docx)


@pytest.mark.req("AUT-6", "AUT-7")
def test_rd7_twin_a_body_paragraph_with_an_empty_side_is_still_removed(tmp_path):
    """RD7 twin: the body-paragraph case still removes the paragraph (no empty numbered paragraph) on the empty branch."""
    root, cli = numbered_option(
        tmp_path, "rd7b", "{'true': '', 'false': 'Time is of the essence.'}", "no"
    )
    ps, docx = filled_xml(cli, root, "yes")
    assert not empty_numbered(ps), empty_numbered(ps)


# ----------------------------------------------------------------------- RD8

BRACKET = "[Time is of the essence.]"


def bracket_option(tmp_path, name):
    from oracle_author import QA

    root, cli = workspace(
        tmp_path, name, ["AGREEMENT", BRACKET, PR("The Buyer shall pay.")]
    )
    tbl = json.loads((root / "authoring/t/proposal.json").read_text("utf-8"))
    rid = next(r["id"] for r in tbl["rows"] if "essence" in (r.get("quote") or ""))
    decision = (
        "{action: accept, class: option, name: strict_time, wording: "
        f"{{'true': 'Time is critical.', 'false': ''}}, wording_origin: author, {QA}}}"
    )
    body = f"turn: 3\nby: Vera Verifier\ndecisions:\n  {rid}: {decision}\n!end\n"
    rc, out = cli("author", "decide", "author/t", "--check", body=body)
    assert rc == 0, out[:500]
    assert cli("author", "tag", "author/t")[0] == 0
    return root, cli


@pytest.mark.xfail(
    strict=True,
    reason="RD8: a bracket paragraph reworded as an option proves UNEXPECTED (exit 13) with the clause shown",
)
@pytest.mark.req("AUT-5", "AUT-7")
def test_rd8_a_reworded_bracket_option_proves_freezes_and_fills(tmp_path):
    """RD8 whole-paragraph bracket accepted as option {true: 'Time is critical.', false: ''}: prove with yes passes, freeze ready, fill yes prints the words, no prints nothing there."""
    root, cli = bracket_option(tmp_path, "rd8")
    overlay = (
        "turn: 5\noverlay:\n  coquill: 3\n  meta: {display_name: Services, category: legal}\n"
        "  fields:\n    strict_time: {label: Strict time}\nby: Vera Verifier\n!end\n"
    )
    assert stage(cli, "t", "enrich", overlay)[0] == 0
    rc, out = stage(cli, "t", "prove", "turn: 6\nsrc1:\n  strict_time: 'yes'\n!end\n")
    assert rc == 0, out[:500]
    rc, out = freeze(cli)
    assert rc == 0, out[:500]
    assert is_ready(root)
    rc, out, docx = author_fill(cli, root, "t", "strict_time: 'yes'\n", name="y.yaml")
    assert rc == 0 and "Time is critical." in paras(docx)
    rc, out, docx = author_fill(cli, root, "t", "strict_time: 'no'\n", name="n.yaml")
    assert rc == 0 and not any("critical" in p for p in paras(docx))


# ----------------------------------------------------------------------- RD9

WHEN_OV = (
    DRAFT
    + "fields:\n  note: {required: false}\n  tier:\n    choices:\n"
    + "      gold: {label: Gold}\n      silver: {label: Silver}\n"
    + "rules:\n  - id: gold_without_note\n    check: \"tier == 'gold'\"\n"
    + '    when: "note == \'\'"\n    message: "Without a note the tier must be gold."\n'
    + "    severity: error\n"
)
WHEN_BODY = [
    "Tier {{ tier }}.{% if note == '' %} No note.{% else %} Note: {{ note }}{% endif %}"
]


@pytest.mark.xfail(
    strict=True,
    reason="RD9: a rule whose `when` compares a skipped value with '' is not evaluated, so it never fires",
)
@pytest.mark.req("ENG-3", "ENG-4")
def test_rd9_a_rule_with_a_skipped_note_in_its_when_is_evaluated(tmp_path):
    """RD9 rule `check: tier == 'gold'`, `when: note == ''`, note skipped, tier silver: the rule fires and fill is refused (exit 3)."""
    root = project(tmp_path, "rd9", WHEN_BODY, WHEN_OV)
    rc, out, err = fill(root, "tier: silver\n")
    assert rc == 3, (rc, out[:500])
    assert not outs(root)


@pytest.mark.req("ENG-3", "ENG-4")
def test_rd9_twin_with_a_note_the_rule_does_not_apply(tmp_path):
    """RD9 twin: with `note: something` the rule does not apply and fill succeeds."""
    root = project(tmp_path, "rd9t", WHEN_BODY, WHEN_OV)
    rc, out, err = fill(root, "tier: silver\nnote: something\n")
    assert rc == 0, out[:500]
    assert "Note: something" in final_paras(root)[0]
