"""Final review (DESIGN section 24), RC1 to RC7, through the real CLI.

Documents are built in code; outputs are read back with zipfile. The RB8
pair in `test_review_final_oracle.py` is not repeated here: these cases sit
beside it and must not contradict it.
"""

from __future__ import annotations

import json
import re
import shutil
import zipfile
from pathlib import Path

import pytest

from oracle_author import Cli, fill as author_fill, is_ready, paras, stage
from oracle_cli import run, start
from test_review_authoring_oracle import (
    CT,
    RELS,
    WNS,
    add_row,
    esc,
    plan_entries,
)
from test_review_oracle import DRAFT, doc_paras, fill, outs, project

OPT = DRAFT + "fields:\n  special_terms: {required: false}\n"


def final_paras(root) -> list[str]:
    docs = outs(root)
    assert docs, "no document was written"
    return doc_paras(docs[0])


def field_line(root) -> str:
    job, rc, out = start(root, "p", "!end\n")
    return next(l for l in out.splitlines() if l.startswith("fields ("))


# ----------------------------------------------------------------------- RC1

CLAUSE = "Special terms apply as set out in Schedule 2."
NE_BODY = [
    "Deal {{ name }}.",
    "{%p if special_terms != '' %}",
    CLAUSE,
    "{%p endif %}",
    "End.",
]
EQ_BODY = [
    "Deal {{ name }}.",
    "{%p if special_terms == '' %}",
    "There are no special terms.",
    "{%p endif %}",
    "End.",
]


@pytest.mark.xfail(
    strict=True,
    reason="RC1: `x != ''` makes the field a boolean (or a choice), so a text answer is not read as text",
)
@pytest.mark.req("ENG-3", "ENG-4")
def test_rc1_a_text_answer_prints_the_clause_tested_against_empty(tmp_path):
    """RC1 `special_terms: As agreed on 1 May` prints the clause tested with `!= ''`."""
    root = project(tmp_path, "rc1", NE_BODY)
    rc, out, err = fill(root, "name: N\nspecial_terms: As agreed on 1 May\n")
    assert rc == 0, out[:400]
    assert CLAUSE in final_paras(root)


@pytest.mark.req("ENG-3", "ENG-4")
@pytest.mark.parametrize("answer", ["yes", "no"])
def test_rc1_yes_and_no_are_both_non_empty_text(tmp_path, answer):
    """RC1 The answers `yes` and `no` are both non-empty text, so both print the clause."""
    root = project(tmp_path, f"rc1{answer}", NE_BODY)
    rc, out, err = fill(root, f"name: N\nspecial_terms: {answer}\n")
    assert rc == 0, out[:400]
    assert CLAUSE in final_paras(root), final_paras(root)


@pytest.mark.xfail(
    strict=True,
    reason="RC1: lint types a field tested only against '' as boolean",
)
@pytest.mark.req("ENG-3", "ENG-4")
def test_rc1_a_field_compared_with_empty_is_text_not_boolean(tmp_path):
    """RC1 lint must not type the field boolean: the field list says text."""
    root = project(tmp_path, "rc1t", NE_BODY)
    entry = next(e for e in field_line(root).split(" | ") if "special_terms" in e)
    assert "bool" not in entry, entry


@pytest.mark.req("ENG-3", "ENG-4")
def test_rc1_an_optional_field_not_given_hides_the_clause(tmp_path):
    """RC1 with the field optional and not given, the `!= ''` clause is absent."""
    root = project(tmp_path, "rc1o", NE_BODY, OPT)
    rc, out, err = fill(root, "name: N\n")
    assert rc == 0, out[:400]
    assert CLAUSE not in final_paras(root)


@pytest.mark.xfail(
    strict=True,
    reason="RC1: `== ''` on a skipped optional is false today, so the no-terms clause is lost",
)
@pytest.mark.req("ENG-3", "ENG-4")
def test_rc1_equal_to_empty_is_true_for_a_skipped_optional(tmp_path):
    """RC1 With `== ''` on an optional field: skipped prints the clause."""
    root = project(tmp_path, "rc1e", EQ_BODY, OPT)
    rc, out, err = fill(root, "name: N\n")
    assert rc == 0, out[:400]
    assert "There are no special terms." in final_paras(root)


@pytest.mark.xfail(
    strict=True,
    reason="RC1: `x == ''` on a given value is mistyped, so the answer is rejected or the clause prints",
)
@pytest.mark.req("ENG-3", "ENG-4")
def test_rc1_equal_to_empty_is_false_for_a_given_value(tmp_path):
    """RC1 With `== ''` on an optional field: a given value does not print the clause."""
    root = project(tmp_path, "rc1g", EQ_BODY, OPT)
    rc, out, err = fill(root, "name: N\nspecial_terms: As agreed\n")
    assert rc == 0, out[:400]
    assert "There are no special terms." not in final_paras(root)


# ----------------------------------------------------------------------- RC2

NOTES_BODY = [
    "Order.{% if notes == '' %} No notes.{% else %} Notes: {{ notes }}{% endif %}"
]
NOTES_OV = DRAFT + "fields:\n  notes: {required: false}\n"


@pytest.mark.xfail(
    strict=True,
    reason="RC2: `notes == ''` on a skipped optional is false, so the else branch prints a blank note",
)
@pytest.mark.req("ENG-3", "ENG-4")
def test_rc2_no_notes_prints_the_no_notes_branch(tmp_path):
    """RC2 `fill` with no notes prints `Order. No notes.`."""
    root = project(tmp_path, "rc2", NOTES_BODY, NOTES_OV)
    rc, out, err = fill(root, "")
    assert rc == 0, out[:400]
    assert final_paras(root)[0].strip() == "Order. No notes."


@pytest.mark.req("ENG-3", "ENG-4")
def test_rc2_a_given_note_prints_the_notes_branch(tmp_path):
    """RC2 `notes: Deliver by hand` prints `Order. Notes: Deliver by hand`."""
    root = project(tmp_path, "rc2g", NOTES_BODY, NOTES_OV)
    rc, out, err = fill(root, "notes: Deliver by hand\n")
    assert rc == 0, out[:400]
    assert final_paras(root)[0].strip() == "Order. Notes: Deliver by hand"


@pytest.mark.req("ENG-4")
def test_rc2_twin_a_skipped_optional_choice_against_a_literal_stays_false(tmp_path):
    """RC2 twin: a skipped optional choice compared with a non-empty literal (`tier == 'gold'`) stays false."""
    ov = (
        DRAFT
        + "fields:\n  tier:\n    required: false\n    choices:\n"
        + "      gold: {label: Gold}\n      silver: {label: Silver}\n"
    )
    body = [
        "Deal.",
        "{% if tier == 'gold' %}Gold terms.{% else %}Other terms.{% endif %}",
    ]
    root = project(tmp_path, "rc2t", body, ov)
    rc, out, err = fill(root, "")
    assert rc == 0, out[:400]
    text = "\n".join(final_paras(root))
    assert "Gold terms." not in text and "Other terms." in text


# ----------------------------------------------------------------- authoring

SIGNED = "Signed for and on behalf of "
INTRO = "This Agreement is made with Merlion Robotics Pte Ltd (the Client)."
VALUE = "Merlion Robotics Pte Ltd"


def PR(*runs: str) -> str:
    return (
        "<w:p>"
        + "".join(f'<w:r><w:t xml:space="preserve">{esc(t)}</w:t></w:r>' for t in runs)
        + "</w:p>"
    )


def mkdocx(path: Path, paragraphs: list[str]) -> Path:
    body = "".join(p if p.startswith("<w:p") else PR(p) for p in paragraphs)
    doc = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{WNS}"><w:body>{body}<w:sectPr/></w:body></w:document>'
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CT.replace("{main}", "document.xml"))
        z.writestr("_rels/.rels", RELS.replace("{main}", "document.xml"))
        z.writestr("word/document.xml", doc)
    return path


def workspace(base: Path, name: str, paragraphs: list[str]):
    d = Path(base) / name
    d.mkdir(parents=True)
    src = mkdocx(d / "form.docx", paragraphs)
    root = d / "proj"
    root.mkdir()
    cli = Cli(root)
    body = (
        "turn: 1\nconfirmed_by: Vera Verifier\nsources:\n"
        f'  form.docx: {{kind: precedent, origin: "fictitious", share_scope: firm, '
        'reuse: {basis: firm_form, quote: "our own form"}}\n!end\n'
    )
    rc, out = cli(
        "author", "intake", "t", "--source", str(src), "--base", str(src), body=body
    )
    assert rc == 0, out[:500]
    assert cli("author", "extract", "author/t")[0] == 0
    assert cli("author", "propose", "author/t")[0] == 0
    return root, cli


def gate1_tag(root, cli, add: str):
    tbl = json.loads((root / "authoring/t/proposal.json").read_text("utf-8"))
    rows = "".join(f"  {r['id']}: reject\n" for r in tbl["rows"])
    body = "turn: 3\nby: Vera Verifier\n" + (f"decisions:\n{rows}" if rows else "")
    body += "add:\n" + add + "!end\n"
    rc, out = cli("author", "decide", "author/t", "--check", body=body)
    assert rc == 0, out[:600]
    assert cli("author", "tag", "author/t")[0] == 0


def enrich_prove(cli, fields: str, answers: str):
    overlay = (
        "turn: 5\noverlay:\n  coquill: 3\n  meta: {display_name: Services, category: legal}\n"
        f"  fields:\n{fields}by: Vera Verifier\n!end\n"
    )
    rc, out = stage(cli, "t", "enrich", overlay)
    assert rc == 0, out[:600]
    rc, out = stage(cli, "t", "prove", f"turn: 6\nsrc1:\n{answers}!end\n")
    assert rc == 0, out[:800]


def freeze(cli, extra=""):
    return stage(
        cli, "t", "freeze", f"turn: 9\nby: Vera Verifier\n{extra}!end\n", version=True
    )


def client_case(tmp_path, name, signature, help_text="", extra="", readme=None, ack=""):
    src = ["SERVICES AGREEMENT", INTRO, "The Buyer shall pay."]
    if signature is not None:
        src.append(signature)
    root, cli = workspace(tmp_path, name, src)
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
    h = f", help: {json.dumps(help_text)}" if help_text else ""
    enrich_prove(
        cli,
        f"    client_name: {{label: Client name{h}}}\n",
        f"  client_name: {VALUE}\n",
    )
    if readme is not None:
        (root / "templates" / "t").mkdir(parents=True, exist_ok=True)
        (root / "templates" / "t" / "README.md").write_text(readme, "utf-8")
    rc, out = freeze(cli, ack)
    return root, cli, rc, out


# ----------------------------------------------------------------------- RC3


@pytest.mark.xfail(
    strict=True,
    reason="RC3: the leak search reads one run at a time, so a value split across runs is not found",
)
@pytest.mark.req("AUT-9", "ENG-18")
def test_rc3_a_value_split_across_runs_is_a_leak(tmp_path):
    """RC3 `Signed for and on behalf of MERLION ROBO` + `TICS PTE LTD` (two runs) left in the template: freeze refuses (exit 13)."""
    sig = PR(SIGNED + "MERLION ROBO", "TICS PTE LTD")
    root, cli, rc, out = client_case(tmp_path, "rc3", sig)
    assert rc == 13, out[:500]
    assert not is_ready(root)


@pytest.mark.req("AUT-9", "ENG-18")
def test_rc3_twin_the_same_text_in_one_run_is_refused(tmp_path):
    """RC3 twin: the same text in one run is refused."""
    root, cli, rc, out = client_case(
        tmp_path, "rc3o", SIGNED + "MERLION ROBOTICS PTE LTD"
    )
    assert rc == 13, out[:500]


@pytest.mark.req("AUT-9", "ENG-18")
def test_rc3_twin_a_precedent_without_such_a_paragraph_freezes_ready(tmp_path):
    """RC3 twin: a precedent with no such paragraph freezes ready."""
    root, cli, rc, out = client_case(tmp_path, "rc3n", None)
    assert rc == 0, out[:500]
    assert is_ready(root)


# ----------------------------------------------------------------------- RC4

NUM = (
    '<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr>'
    '<w:r><w:t xml:space="preserve">{}</w:t></w:r></w:p>'
)
TIME = "Time is of the essence."


def numbered_option(tmp_path, name, wording, prove_answer):
    src = ["AGREEMENT", NUM.format(TIME), NUM.format("The Buyer shall pay.")]
    root, cli = workspace(tmp_path, name, src)
    add = add_row(
        TIME,
        (0, len(TIME)),
        1,
        "option",
        "strict_time",
        f"wording: {wording}, wording_origin: author, ",
    )
    gate1_tag(root, cli, add)
    enrich_prove(
        cli,
        "    strict_time: {label: Strict time}\n",
        f"  strict_time: '{prove_answer}'\n",
    )
    rc, out = freeze(cli)
    assert rc == 0, out[:500]
    return root, cli


def filled_xml(cli, root, answer):
    rc, out, docx = author_fill(
        cli, root, "t", f"strict_time: '{answer}'\n", name=f"{answer}.yaml"
    )
    assert rc == 0 and docx is not None, out
    with zipfile.ZipFile(docx) as z:
        x = z.read("word/document.xml").decode()
    return re.findall(r"<w:p>.*?</w:p>|<w:p [^>]*>.*?</w:p>", x, re.S), docx


def empty_numbered(ps) -> list[str]:
    out = []
    for p in ps:
        text = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", p))
        if "<w:numPr>" in p and not text.strip():
            out.append(p)
    return out


@pytest.mark.xfail(
    strict=True,
    reason="RC4: a whole-paragraph option with one empty side leaves an empty numbered paragraph",
)
@pytest.mark.req("AUT-6", "AUT-7")
def test_rc4_an_empty_true_side_removes_the_numbered_paragraph(tmp_path):
    """RC4 option `strict_time` with {'true': '', 'false': 'Time is of the essence.'}: filling `yes` leaves no empty numbered paragraph before "The Buyer shall pay."."""
    root, cli = numbered_option(
        tmp_path, "rc4", "{'true': '', 'false': 'Time is of the essence.'}", "no"
    )
    ps, docx = filled_xml(cli, root, "yes")
    assert not empty_numbered(ps), empty_numbered(ps)
    assert TIME not in paras(docx)


@pytest.mark.req("AUT-6", "AUT-7")
def test_rc4_the_clause_prints_once_numbered_when_false(tmp_path):
    """RC4 with `no` the clause prints once, numbered."""
    root, cli = numbered_option(
        tmp_path, "rc4n", "{'true': '', 'false': 'Time is of the essence.'}", "no"
    )
    ps, docx = filled_xml(cli, root, "no")
    assert paras(docx).count(TIME) == 1
    clause = next(p for p in ps if TIME in p)
    assert "<w:numPr>" in clause


@pytest.mark.req("AUT-6", "AUT-7")
def test_rc4_twin_the_default_whole_paragraph_option_removes_it_when_false(tmp_path):
    """RC4 twin: the default whole-paragraph option (both wording sides empty) removes the paragraph when false."""
    root, cli = numbered_option(tmp_path, "rc4t", "{'true': '', 'false': ''}", "yes")
    ps, docx = filled_xml(cli, root, "no")
    assert TIME not in paras(docx)
    assert not empty_numbered(ps), empty_numbered(ps)


# ----------------------------------------------------------------------- RC5


@pytest.mark.xfail(
    strict=True,
    reason="RC5: freeze searches the staging folder only, so a README in the pack root is not read",
)
@pytest.mark.req("AUT-9", "ENG-18")
def test_rc5_a_readme_naming_the_client_is_a_leak(tmp_path):
    """RC5 a README.md in templates/<pack>/ naming the client's whole value: freeze refuses (exit 13)."""
    root, cli, rc, out = client_case(
        tmp_path, "rc5", None, readme=f"Template made from the {VALUE} engagement.\n"
    )
    assert rc == 13, out[:500]


@pytest.mark.req("AUT-9", "ENG-18")
def test_rc5_twin_a_readme_with_ordinary_words_freezes(tmp_path):
    """RC5 twin: a readme with ordinary words freezes."""
    root, cli, rc, out = client_case(
        tmp_path, "rc5t", None, readme="Services agreement template.\n"
    )
    assert rc == 0, out[:500]


# ----------------------------------------------------------------------- RC6

HELP = "e.g. Merlion; ask the Robotics authority"


@pytest.mark.xfail(
    strict=True,
    reason="RC6: a leak_ack for one word overrules the whole finding, so the other word is let through",
)
@pytest.mark.req("AUT-9", "ENG-18")
def test_rc6_an_ack_for_one_word_does_not_overrule_the_other(tmp_path):
    """RC6 help naming Merlion and Robotics with `leak_ack` for Robotics only: freeze still refuses, naming Merlion."""
    root, cli, rc, out = client_case(
        tmp_path,
        "rc6",
        None,
        help_text=HELP,
        ack="leak_ack:\n  - {value: Robotics, reason: an ordinary word}\n",
    )
    assert rc == 13, out[:500]
    assert "Merlion" in out, out[:600]


@pytest.mark.req("AUT-9", "ENG-18")
def test_rc6_twin_acks_for_both_words_freeze_ready(tmp_path):
    """RC6 twin: acks for both words freeze ready."""
    ack = (
        "leak_ack:\n  - {value: Merlion, reason: an ordinary word}\n"
        "  - {value: Robotics, reason: an ordinary word}\n"
    )
    root, cli, rc, out = client_case(tmp_path, "rc6t", None, help_text=HELP, ack=ack)
    assert rc == 0, out[:500]
    assert is_ready(root)


# ----------------------------------------------------------------------- RC7

YEAR_BODY = [
    "On {{ signing_date }} year {{ year }}.",
    "{%p if signing_date|date('yyyy') == year %}",
    "SAME YEAR.",
    "{%p endif %}",
    "End.",
]


@pytest.mark.xfail(
    strict=True,
    reason="RC7: a text-class filter result compared with a number field lints clean",
)
@pytest.mark.req("ENG-4", "ENG-10")
def test_rc7_a_text_filter_result_against_a_number_field_is_tpl027(tmp_path):
    """RC7 `signing_date|date('yyyy') == year` with `year: {type: number}`: lint TPL027."""
    root = project(
        tmp_path, "rc7", YEAR_BODY, DRAFT + "fields:\n  year: {type: number}\n"
    )
    rc, out, err = run(root, ["lint", "p"])
    assert "TPL027" in out + err, out[:500]


@pytest.mark.req("ENG-4", "ENG-10")
def test_rc7_twin_a_text_year_matches_the_formatted_date(tmp_path):
    """RC7 twin: `year` untyped and printed, answer 2026, prints the block."""
    root = project(tmp_path, "rc7t", YEAR_BODY)
    rc, out, err = fill(root, "signing_date: 1 March 2026\nyear: 2026\n")
    assert rc == 0, out[:400]
    assert "SAME YEAR." in final_paras(root)
