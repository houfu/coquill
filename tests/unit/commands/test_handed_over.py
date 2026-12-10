"""Templates and earlier documents the user hands over (DESIGN.md §27):
a loose Word file, a template given as text, and ``adapt``.

Everything runs through the real CLI, in a folder with no ``templates/``
(the case the pilot showed: the file is in the conversation, not in a
library).
"""

from __future__ import annotations

import json
import shutil

import pytest

from l_helpers import Project, make_docx

LETTER_MD = """\
{{ sender_name }}
{{ sender_address }}

Dear {{ recipient_name }},

## Notice about order {{ order_ref }}

We write about **your order**.

| Item | Amount |
| --- | ---: |
| Order {{ order_ref }} | {{ amount }} |

Yours faithfully,
{{ sender_name }}
"""

EARLIER_MD = """\
Alder Works Pte. Ltd.
1 Fern Road, Singapore

3 March 2027

Dear Birch Co,

## Notice about order A-1

We write about **order A-1** placed by Birch Co. We will seek interest and costs.

| Item | Amount |
| --- | ---: |
| Order A-1 | S$100 |
| Delivery | S$20 |

Yours faithfully,
Alder Works Pte. Ltd.
"""

VALUES = (
    "!role self\n!from file:instructions.md\n"
    "sender_name: Cedar Mills Pte. Ltd.\nsender_address: 9 Quay Lane\n"
    "recipient_name: Dune & Co\norder_ref: ZX-77\namount: S$2,450\n!end\n"
)

ADAPT_BODY = """\
name: notice
replace:
  - {find: "Alder Works Pte. Ltd.", field: sender_name}
  - {find: "1 Fern Road, Singapore", field: sender_address}
  - {find: "Birch Co", field: recipient_name}
  - {find: "A-1", field: order_ref}
  - {find: "S$100", field: amount}
remove:
  - "We will seek interest and costs."
!end
"""


class Bare(Project):
    """A project folder with nothing in it: no templates/, no output/."""

    def __init__(self, root):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)

    def write(self, name: str, text: str):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path


@pytest.fixture
def bare(tmp_path) -> Bare:
    return Bare(tmp_path / "work")


def job_of(result) -> str:
    return result.out.splitlines()[0].rsplit("job: ", 1)[1].strip()


# --- a loose Word file ----------------------------------------------------------


@pytest.mark.req("GEN-14", "GEN-18")
def test_loose_docx_beside_another_keeps_working_and_is_left_alone(bare):
    up = bare.root / "uploads"
    up.mkdir()
    make_docx(up / "client form.docx", ["Dear {{ client_name }},", "{{ body_text }}"])
    make_docx(up / "other.docx", ["Dear {{ someone }},"])
    before = sorted(p.name for p in up.iterdir())
    r = bare.cli("start", "./uploads/client form.docx", stdin="!role self\n!end\n")
    assert r.code == 0, r.out
    job = job_of(r)
    assert job.startswith("client_form_")  # named after the file, not the folder
    assert "PCK007: client_form is draft" in r.out
    r = bare.cli("set", job, stdin="!turn 2\nclient_name: Dune & Co\n!end\n")
    assert r.code == 0 and "accepted: client_name" in r.out, r.out
    # nothing was written beside the user's file
    assert sorted(p.name for p in up.iterdir()) == before


@pytest.mark.req("GEN-18")
def test_bare_file_name_is_found_in_the_working_folder(bare):
    make_docx(bare.root / "form.docx", ["Dear {{ client_name }},"])
    r = bare.cli("start", "form.docx", stdin="!role self\n!end\n")
    assert r.code == 0 and job_of(r).startswith("form_"), r.out


@pytest.mark.req("GEN-18")
def test_same_file_twice_is_the_same_pack(bare):
    make_docx(bare.root / "form.docx", ["Dear {{ client_name }},"])
    bare.cli("start", "form.docx", stdin="!role self\n!end\n")
    bare.cli("start", "form.docx", stdin="client_name: A\n!end\n")
    packs = [p for p in (bare.root / ".coquill" / "packs").iterdir()]
    assert len(packs) == 1
    origin = json.loads((packs[0] / "form" / "origin.json").read_text())
    assert origin["kind"] == "template" and origin["format"] == "word"
    assert origin["source_name"] == "form.docx"


@pytest.mark.req("GEN-18")
def test_file_inside_a_pack_is_still_that_pack(project):
    d = project.simple("nda", ["Dear {{ client_name }},"], overlay="coquill: 3\n")
    r = project.cli("start", str(d / "nda.docx"), stdin="!role self\n!end\n")
    assert r.code == 0 and job_of(r).startswith("nda_"), r.out
    assert not (project.root / ".coquill" / "packs").exists()


@pytest.mark.req("GEN-18")
@pytest.mark.parametrize(
    "name, code, needle",
    [
        ("missing.docx", 6, "No file at missing.docx"),
        ("old.rtf", 9, "Rich Text Format"),
        ("./scan.pdf", 6, "not a template CoQuill can read"),
    ],
)
def test_unreadable_files_say_why(bare, name, code, needle):
    for present in ("old.rtf", "scan.pdf"):
        (bare.root / present).write_bytes(b"x")
    r = bare.cli("start", name, stdin="!end\n")
    assert r.code == code and needle in r.out, r.out


@pytest.mark.req("GEN-18")
def test_document_without_tags_points_to_adapt(bare):
    bare.write("earlier.md", EARLIER_MD)
    r = bare.cli("start", "earlier.md", stdin="!end\n")
    assert r.code == 9, r.out
    assert "earlier.md has no {{ }} tags" in r.out and "`adapt`" in r.out
    assert not (bare.root / "output").exists()


# --- a template given as text ---------------------------------------------------


@pytest.mark.req("GEN-18")
def test_markdown_template_fills_and_comes_back_as_markdown(bare):
    bare.write("letter.md", LETTER_MD)
    r = bare.cli("start", "./letter.md", stdin=VALUES)
    assert r.code == 0 and "state: review" in r.out, r.out
    job = job_of(r)
    r = bare.cli("finish", job, "--no-pdf")
    assert r.code == 0, r.out
    kinds = [ln.split()[0] for ln in r.lines("outputs")]
    assert kinds == ["docx", "txt", "md", "record"]
    out = (bare.root / "output" / job / f"{job}.md").read_text(encoding="utf-8")
    assert out == (
        "Cedar Mills Pte. Ltd.\n9 Quay Lane\n\nDear Dune & Co,\n\n"
        "## Notice about order ZX-77\n\nWe write about **your order**.\n\n"
        "| Item | Amount |\n| --- | ---: |\n| Order ZX-77 | S$2,450 |\n\n"
        "Yours faithfully,\nCedar Mills Pte. Ltd.\n"
    )
    assert bare.root.joinpath("letter.md").read_text(encoding="utf-8") == LETTER_MD


@pytest.mark.req("GEN-18", "GEN-8")
def test_text_template_fills_unattended_with_gaps_reported(bare):
    bare.write("letter.txt", "Dear {{ recipient_name }},\n\nRef {{ order_ref }}.\n")
    bare.write("answers.yaml", "recipient_name: Dune & Co\n")
    r = bare.cli("fill", "letter.txt", "--answers", "answers.yaml", "--no-pdf")
    assert r.code == 3 and "order_ref" in "\n".join(r.lines("gaps")), r.out
    r = bare.cli(
        "fill", "letter.txt", "--answers", "answers.yaml", "--no-pdf", "--draft"
    )
    assert r.code == 0, r.out
    md = next(bare.root.glob("output/*/*_DRAFT.md")).read_text(encoding="utf-8")
    assert md == "Dear Dune & Co,\n\nRef [PENDING: Order ref].\n"


@pytest.mark.req("GEN-18")
def test_word_template_gets_no_markdown_rendition(bare):
    make_docx(bare.root / "form.docx", ["Dear {{ client_name }},"])
    r = bare.cli("start", "form.docx", stdin="!role self\nclient_name: A\n!end\n")
    r = bare.cli("finish", job_of(r), "--no-pdf")
    assert [ln.split()[0] for ln in r.lines("outputs")] == ["docx", "txt", "record"]


@pytest.mark.req("GEN-18")
def test_text_that_is_not_utf8_is_refused(bare):
    (bare.root / "bad.txt").write_bytes(b"Dear {{ a }} caf\xe9\n")
    r = bare.cli("start", "bad.txt", stdin="!end\n")
    assert r.code == 5 and "not UTF-8" in r.out, r.out


# --- find ---------------------------------------------------------------------------


@pytest.mark.req("GEN-5", "GEN-18")
def test_find_lists_loose_files_and_says_what_to_do(bare):
    bare.write("letter.md", LETTER_MD)
    bare.write("README.md", "No tags here.\n")
    make_docx(bare.root / "old letter.docx", ["Dear Birch Co,"])
    r = bare.cli("find", stdin="a notice about an order\n!end\n")
    assert r.code == 0 and "match: none" in r.out
    assert r.lines("file") == [
        "letter.md (template; start ./letter.md)",
        'old letter.docx (document; no tags: adapt "./old letter.docx")',
    ]
    check = r.lines("checks")[0]
    assert "start <file>" in check and "adapt <file>" in check
    assert "stop and tell the user" in check


@pytest.mark.req("GEN-5")
def test_find_still_ranks_packs_when_there_are_some(project):
    project.simple("order_notice", ["Dear {{ client_name }},"])
    r = project.cli("find", stdin="order notice\n!end\n")
    assert "match: exact" in r.out and "candidate: 1 order_notice" in r.out


# --- adapt ----------------------------------------------------------------------------


@pytest.mark.req("GEN-19")
def test_adapt_makes_a_draft_that_differs_only_as_listed(bare):
    bare.write("earlier.md", EARLIER_MD)
    r = bare.cli("adapt", "earlier.md", stdin=ADAPT_BODY)
    assert r.code == 0, r.out
    assert r.lines("change") == [
        'sender_name replaces "Alder Works Pte. Ltd." x2',
        'sender_address replaces "1 Fern Road, Singapore"',
        'recipient_name replaces "Birch Co" x2',
        'order_ref replaces "A-1" x3',
        'amount replaces "S$100"',
        'removed " We will seek interest and costs."',
    ]
    template = r.lines("start")[0].split(" ", 1)[0]
    assert template.startswith(".coquill/packs/") and template.endswith("/notice.docx")
    assert "PCK007: notice is draft" in r.out
    assert not (bare.root / "templates").exists()

    r = bare.cli("start", template, stdin=VALUES)
    assert r.code == 0 and "state: review" in r.out, r.out
    job = job_of(r)
    r = bare.cli("finish", job, "--no-pdf")
    assert r.code == 0 and "signoff warn" in r.out, r.out
    out = (bare.root / "output" / job / f"{job}_DRAFT.md").read_text(encoding="utf-8")
    # the earlier document, with only the named texts changed
    want = (
        EARLIER_MD.replace("Alder Works Pte. Ltd.", "Cedar Mills Pte. Ltd.")
        .replace("1 Fern Road, Singapore", "9 Quay Lane")
        .replace("Birch Co", "Dune & Co")
        .replace("A-1", "ZX-77")
        .replace("S$100", "S$2,450")
        .replace(" We will seek interest and costs.", "")
    )
    assert out == want
    assert bare.root.joinpath("earlier.md").read_text(encoding="utf-8") == EARLIER_MD


@pytest.mark.req("GEN-19")
def test_adapted_output_stays_a_draft_until_signed_off(bare):
    bare.write("earlier.md", EARLIER_MD)
    r = bare.cli("adapt", "earlier.md", stdin=ADAPT_BODY)
    template = r.lines("start")[0].split(" ", 1)[0]
    job = job_of(bare.cli("start", template, stdin=VALUES))
    bare.cli("finish", job, "--no-pdf")
    names = sorted(p.name for p in (bare.root / "output" / job).iterdir())
    assert f"{job}_DRAFT.docx" in names and f"{job}.docx" not in names
    r = bare.cli("signoff", job, stdin="by: Jane Tan\n!end\n")
    assert r.code == 0, r.out
    names = sorted(p.name for p in (bare.root / "output" / job).iterdir())
    assert f"{job}.docx" in names


@pytest.mark.req("GEN-19")
def test_adapt_works_on_a_word_document_with_optional_parts(bare):
    from coquill_engine.word import fromtext

    fromtext.write_docx(EARLIER_MD, bare.root / "earlier.docx")
    body = (
        'replace:\n  - {find: "Alder Works Pte. Ltd.", field: sender_name}\n'
        "optional:\n"
        '  - {find: "We will seek interest and costs.", field: include_costs}\n'
        '  - {find: "Dear Birch Co,", field: include_salutation}\n'
        '  - {find: "Delivery", field: include_delivery_row, row: true}\n'
        'insert:\n  - {after: "placed by Birch Co.", field: extra_sentence}\n!end\n'
    )
    r = bare.cli("adapt", "./earlier.docx", stdin=body)
    assert r.code == 0, r.out
    assert (
        'include_delivery_row (yes/no) keeps or drops "Delivery" (table row)'
        in r.lines("change")
    )
    template = r.lines("start")[0].split(" ", 1)[0]
    bare.write(
        "answers.yaml",
        'sender_name: Cedar Mills\ninclude_costs: "no"\ninclude_salutation: "yes"\n'
        'include_delivery_row: "no"\nextra_sentence: "It arrived late."\n',
    )
    r = bare.cli("fill", template, "--answers", "answers.yaml", "--no-pdf")
    assert r.code == 0, r.out
    text = next(bare.root.glob("output/*/*_DRAFT.txt")).read_text(encoding="utf-8")
    assert "Cedar Mills\n1 Fern Road" in text
    assert "placed by Birch Co. It arrived late.\n" in text
    assert "interest and costs" not in text
    assert "Dear Birch Co," in text
    assert "Order A-1\tS$100" in text and "Delivery" not in text
    # a Word source gets no Markdown rendition
    assert not list(bare.root.glob("output/*/*.md")) or all(
        p.name == "record.md" for p in bare.root.glob("output/*/*.md")
    )


@pytest.mark.req("GEN-19")
def test_adapt_refuses_whole_body_and_writes_nothing(bare):
    bare.write("earlier.md", EARLIER_MD)
    body = (
        "replace:\n"
        '  - {find: "Alder Works Ltd", field: sender_name}\n'
        '  - {find: "A-", field: Order}\n'
        '  - {find: "Birch Co", field: recipient_name}\n'
        '  - {find: "Dear Birch", field: salutation}\n'
        '  - {find: "S$10", field: amount}\n'
        "!end\n"
    )
    r = bare.cli("adapt", "earlier.md", stdin=body)
    assert r.code == 5 and r.out.startswith("state: error"), r.out
    rejected = "\n".join(r.lines("rejected"))
    assert "replace[1]: this text is not in the document" in rejected
    assert "replace[2]: needs `field`" in rejected
    assert "overlaps" in rejected
    assert "replace[5]" in rejected and "inside a longer one" in rejected
    packs = bare.root / ".coquill" / "packs"
    assert not packs.exists() or not any(packs.iterdir())


@pytest.mark.req("GEN-19")
def test_adapt_word_boundary_and_occurrence(bare):
    bare.write(
        "doc.md", "Order A-1 and order A-10.\n\nSee A-1 again, and A-1 once more.\n"
    )
    body = 'replace:\n  - {find: "A-1", field: ref, occurrence: 2}\n!end\n'
    r = bare.cli("adapt", "doc.md", stdin=body)
    assert r.code == 0, r.out
    template = bare.root / r.lines("start")[0].split(" ", 1)[0]
    from coquill_engine.word.text import docx_to_text

    assert docx_to_text(template) == (
        "Order A-1 and order A-10.\nSee {{ ref }} again, and A-1 once more.\n"
    )
    body = 'replace:\n  - {find: "A-1", field: ref, occurrence: 4}\n!end\n'
    r = bare.cli("adapt", "doc.md", stdin=body)
    assert r.code == 5 and "there 3 time(s)" in r.out, r.out


@pytest.mark.req("GEN-19")
def test_adapt_is_repeatable_and_keeps_its_record(bare):
    bare.write("earlier.md", EARLIER_MD)
    first = bare.cli("adapt", "earlier.md", stdin=ADAPT_BODY)
    template = bare.root / first.lines("start")[0].split(" ", 1)[0]
    data = template.read_bytes()
    second = bare.cli("adapt", "earlier.md", stdin=ADAPT_BODY)
    assert second.out == first.out and template.read_bytes() == data
    origin = json.loads((template.parent / "origin.json").read_text(encoding="utf-8"))
    assert origin["kind"] == "adapted" and origin["source_name"] == "earlier.md"
    assert [c["op"] for c in origin["changes"]].count("remove") == 1
    overlay = (template.parent / "coquill.yaml").read_text(encoding="utf-8")
    assert "review: required" in overlay and "status: draft" in overlay
    assert (template.parent / "source" / "notice.docx").is_file()


@pytest.mark.req("GEN-19")
@pytest.mark.parametrize(
    "body, code, needle",
    [
        ("", 5, "adapt needs a body"),
        ("- a\n!end\n", 5, "must be a YAML mapping"),
        ("rewrite: all\n!end\n", 5, "unknown key: rewrite"),
        ("name: x\n!end\n", 5, "nothing to do"),
        ('replace:\n  - {find: "A-1", field: ref}\n', 5, "!end"),
    ],
)
def test_adapt_bad_bodies(bare, body, code, needle):
    bare.write("earlier.md", EARLIER_MD)
    r = bare.cli("adapt", "earlier.md", stdin=body)
    assert r.code == code and needle in r.out, r.out


@pytest.mark.req("GEN-19")
def test_adapt_refuses_a_template_and_a_missing_file(bare):
    bare.write("letter.md", LETTER_MD)
    r = bare.cli("adapt", "letter.md", stdin=ADAPT_BODY)
    assert r.code == 5 and "already holds template tags" in r.out, r.out
    r = bare.cli("adapt", "nope.md", stdin=ADAPT_BODY)
    assert r.code == 6 and "no file at nope.md" in r.out, r.out


@pytest.mark.req("GEN-19", "ENG-13")
def test_adapt_json(bare):
    bare.write("earlier.md", EARLIER_MD)
    r = bare.json("adapt", "earlier.md", stdin=ADAPT_BODY)
    assert r.code == 0
    payload = r.data["payload"]
    assert set(payload) == {"source", "template", "fields", "changes"}
    assert payload["source"] == "earlier.md"
    assert payload["fields"] == [
        "sender_name",
        "sender_address",
        "recipient_name",
        "order_ref",
        "amount",
    ]


@pytest.mark.req("GEN-18")
def test_a_job_whose_private_pack_is_gone_says_how_to_resume(bare):
    bare.write("letter.md", LETTER_MD)
    job = job_of(bare.cli("start", "letter.md", stdin=VALUES))
    r = bare.cli("status")
    assert job in r.out, r.out
    shutil.rmtree(bare.root / ".coquill" / "packs")
    r = bare.cli("status", job)
    assert r.code == 6 and "resume" in r.out, r.out


@pytest.mark.req("GEN-18", "ENG-21")
def test_purging_a_job_leaves_the_private_pack(bare):
    bare.write("letter.md", LETTER_MD)
    job = job_of(bare.cli("start", "letter.md", stdin=VALUES))
    r = bare.cli("purge", job, "--yes")
    assert r.code == 0, r.out
    assert not (bare.root / "output" / job).exists()
    assert list((bare.root / ".coquill" / "packs").glob("*/letter/letter.docx"))


@pytest.mark.req("GEN-19")
def test_a_match_inside_a_longer_replaced_text_goes_with_the_longer_one(bare):
    bare.write(
        "doc.md",
        "Alder Works\n\nPlease pay Alder Works by cheque. Thank you.\n\nAlder Works\n",
    )
    body = (
        "replace:\n"
        '  - {find: "Alder Works", field: sender_name}\n'
        '  - {find: "Please pay Alder Works by cheque.", field: payment_line}\n'
        "!end\n"
    )
    r = bare.cli("adapt", "doc.md", stdin=body)
    assert r.code == 0, r.out
    assert r.lines("change") == [
        'sender_name replaces "Alder Works" x2',
        'payment_line replaces "Please pay Alder Works by cheque."',
    ]
    # an entry whose every match is swallowed is said, not dropped in silence
    body = (
        "replace:\n"
        '  - {find: "cheque", field: method}\n'
        '  - {find: "Please pay Alder Works by cheque.", field: payment_line}\n'
        "!end\n"
    )
    r = bare.cli("adapt", "doc.md", stdin=body)
    assert r.code == 5 and "replace[1]" in r.out and "leave this entry out" in r.out
    # a partial overlap is still refused
    body = (
        "replace:\n"
        '  - {find: "pay Alder Works", field: a}\n'
        '  - {find: "Alder Works by cheque", field: b}\n'
        "!end\n"
    )
    r = bare.cli("adapt", "doc.md", stdin=body)
    assert r.code == 5 and "overlaps" in r.out, r.out


# --- resume -----------------------------------------------------------------------


def lose_private_packs(bare):
    shutil.rmtree(bare.root / ".coquill" / "packs")


@pytest.mark.req("GEN-14", "GEN-18")
def test_resume_with_the_text_template_finds_the_same_pack(bare):
    bare.write("letter.md", LETTER_MD)
    job = job_of(bare.cli("start", "letter.md", stdin=VALUES))
    job_file = bare.root / "output" / job / f"{job}.job.json"
    lose_private_packs(bare)
    assert bare.cli("status", job).code == 6
    r = bare.cli("resume", str(job_file), "--template", "letter.md")
    assert r.code == 0 and "OVL005" not in r.out, r.out  # same bytes, same hash
    r = bare.cli("finish", job, "--no-pdf")
    assert r.code == 0 and "outputs: md" in r.out, r.out


@pytest.mark.req("GEN-14", "GEN-18")
def test_resume_with_a_loose_docx_beside_another(bare):
    up = bare.root / "uploads"
    up.mkdir()
    make_docx(up / "form.docx", ["Dear {{ client_name }},"])
    make_docx(up / "other.docx", ["Dear {{ someone }},"])
    job = job_of(bare.cli("start", "uploads/form.docx", stdin="!role self\n!end\n"))
    job_file = bare.root / "output" / job / f"{job}.job.json"
    lose_private_packs(bare)
    r = bare.cli("resume", str(job_file), "--template", "uploads/form.docx")
    assert r.code == 0, r.out
    r = bare.cli("set", job, stdin="!turn 2\nclient_name: Dune & Co\n!end\n")
    assert r.code == 0 and "accepted: client_name" in r.out, r.out


@pytest.mark.req("GEN-19")
def test_adapted_draft_resumes_after_the_same_adapt_again(bare):
    bare.write("earlier.md", EARLIER_MD)
    first = bare.cli("adapt", "earlier.md", stdin=ADAPT_BODY)
    template = first.lines("start")[0].split(" ", 1)[0]
    job = job_of(bare.cli("start", template, stdin=VALUES))
    job_file = bare.root / "output" / job / f"{job}.job.json"
    lose_private_packs(bare)
    again = bare.cli("adapt", "earlier.md", stdin=ADAPT_BODY)
    assert again.out == first.out  # the same pack at the same place
    r = bare.cli("resume", str(job_file), "--template", template)
    assert r.code == 0 and "OVL005" not in r.out, r.out
    r = bare.cli("finish", job, "--no-pdf")
    assert r.code == 0 and "_DRAFT.docx" in r.out, r.out
