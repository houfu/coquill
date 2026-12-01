"""Review oracle: the code reviewer's reproductions, through the real CLI.

Each case pins the property on its refuse/wrong side and has a twin on the
accept side that must pass today and keep passing. Documents are built in
code; outputs are read back with zipfile and ElementTree.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest

from oracle_cli import lines, run, set_, start
from oracle_docx import make_docx

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
DRAFT = "coquill: 3\nmeta: {status: draft}\n"


def project(base: Path, name: str, body, overlay: str | None = DRAFT, pack="p") -> Path:
    root = Path(base) / name
    (root / "templates" / pack).mkdir(parents=True)
    (root / "output").mkdir()
    make_docx(root / "templates" / pack / "t.docx", body)
    if overlay is not None:
        (root / "templates" / pack / "coquill.yaml").write_text(
            overlay, encoding="utf-8"
        )
    return root


def doc_paras(docx: Path) -> list[str]:
    with zipfile.ZipFile(docx) as z:
        tree = ET.fromstring(z.read("word/document.xml"))
    return ["".join(t.text or "" for t in p.iter(W + "t")) for p in tree.iter(W + "p")]


def outs(root: Path, pattern="*.docx") -> list[Path]:
    return sorted((root / "output").rglob(pattern))


def fill(root, answers: str, pack="p", extra=(), name="a.yaml"):
    f = root / name
    f.write_text(answers, encoding="utf-8")
    return run(root, ["fill", pack, "--answers", str(f), "--no-pdf", *extra])


def final_text(root) -> list[str]:
    docs = [d for d in outs(root) if "_DRAFT" not in d.name]
    assert docs, "no final document was written"
    return doc_paras(docs[0])


# ----------------------------------------------------------------------- RV1

NESTED = [
    "Agreement for {{ client }}.",
    "{%p if include_a %}",
    "Part A applies.",
    "{%p if include_b %}",
    "Part B applies. Note: {{ b_note }}",
    "{%p endif %}",
    "{%p endif %}",
    "End.",
]
NESTED_OV = (
    DRAFT
    + 'fields:\n  include_a: {default: "no"}\n  include_b: {default: "no"}\n'
    + "  b_note: {required: false}\n"
)
NOTE = "Special terms agreed"
DEPENDANT_FIRST = f"b_note: {NOTE}\ninclude_b: yes\ninclude_a: yes\nclient: Acme\n"
GATE_FIRST = f"client: Acme\ninclude_a: yes\ninclude_b: yes\nb_note: {NOTE}\n"


@pytest.mark.xfail(
    strict=True,
    reason="RV1: fill drops the note: a dependant listed before its gates is rejected as not used",
)
@pytest.mark.req("ENG-5", "GEN-8")
def test_rv1_fill_prints_the_note_when_the_answers_list_the_dependant_first(tmp_path):
    """RV1 `fill` with answers in the order b_note, include_b, include_a, client prints the note."""
    root = project(tmp_path, "rv1", NESTED, NESTED_OV)
    rc, out, err = fill(root, DEPENDANT_FIRST)
    assert any(f"Note: {NOTE}" in p for p in final_text(root)), (rc, out[:600])


@pytest.mark.req("ENG-5", "GEN-8")
def test_rv1_twin_fill_prints_the_note_when_the_gates_come_first(tmp_path):
    """RV1 twin: the gate-first order prints the note."""
    root = project(tmp_path, "rv1t", NESTED, NESTED_OV)
    rc, out, err = fill(root, GATE_FIRST)
    assert rc == 0, out[:400]
    assert any(f"Note: {NOTE}" in p for p in final_text(root))


@pytest.mark.xfail(
    strict=True, reason="RV1: the same order in one set body also loses the note"
)
@pytest.mark.req("ENG-5", "GEN-5")
def test_rv1_a_single_set_body_with_the_dependant_first_prints_the_note(tmp_path):
    """RV1 one `set` body in the dependant-first order, then finish: the note prints."""
    root = project(tmp_path, "rv1s", NESTED, NESTED_OV)
    job, rc, out = start(root, "p", "!end\n")
    assert job, out
    rc, out = set_(root, job, f"!turn 2\n{DEPENDANT_FIRST}!end\n")
    rc, out, _ = run(root, ["finish", job, "--no-pdf"])
    assert rc == 0, out[:500]
    assert any(f"Note: {NOTE}" in p for p in final_text(root))


# ----------------------------------------------------------------------- RV2


@pytest.mark.xfail(
    strict=True, reason="RV2: a batch row with a rejected value is reported as plain ok"
)
@pytest.mark.req("GEN-11", "ENG-5")
def test_rv2_a_batch_row_with_an_unused_value_shows_the_rejected_line_and_warns(
    tmp_path,
):
    """RV2 a batch row carrying a value that is not used shows the rejected line and is marked warn, not plain ok."""
    root = project(tmp_path, "rv2", NESTED, NESTED_OV)
    (root / "rows.csv").write_text(
        "client,include_a,b_note\nAcme,no,Hidden note\n", encoding="utf-8"
    )
    rc, out, err = run(
        root, ["batch", "p", "--rows", str(root / "rows.csv"), "--no-pdf"]
    )
    body = "\n".join(l for l in out.splitlines() if "PCK007" not in l).lower()
    assert "rejected" in body or "not used" in body, out[:600]
    assert re.search(r"row \d+ warn", body), out[:600]


@pytest.mark.req("GEN-11", "ENG-5")
def test_rv2_twin_a_clean_batch_row_is_ok(tmp_path):
    """RV2 twin: a clean row is ok."""
    root = project(tmp_path, "rv2t", ["Client: {{ client }}"])
    (root / "rows.csv").write_text("client\nAcme\n", encoding="utf-8")
    rc, out, err = run(
        root, ["batch", "p", "--rows", str(root / "rows.csv"), "--no-pdf"]
    )
    assert rc == 0, out[:400]
    assert re.search(r"\bok\b", out), out[:400]
    body = "\n".join(l for l in out.splitlines() if "PCK007" not in l).lower()
    assert "rejected" not in body and "warn" not in body


# ----------------------------------------------------------------------- RV3

COMPUTED_OV = (
    DRAFT + "fields:\n  fee: {type: number}\n  qty: {type: number}\n"
    '  approver: {required: true}\ncomputed:\n  total: "fee * qty"\n'
)
COMPUTED_BODY = [
    "Fee {{ fee }} qty {{ qty }}.",
    "{%p if total > 100 %}",
    "Large order approved by {{ approver }}.",
    "{%p endif %}",
    "End.",
]


@pytest.mark.xfail(
    strict=True,
    reason="RV3: a field behind a condition on a computed value is never asked",
)
@pytest.mark.req("ENG-3", "GEN-5")
def test_rv3_a_field_behind_a_computed_condition_is_asked_and_printed(tmp_path):
    """RV3 with fee 50 and qty 5 the interview asks for approver, accepts it, and the document names the approver."""
    root = project(tmp_path, "rv3", COMPUTED_BODY, COMPUTED_OV)
    job, rc, out = start(root, "p", "!turn 1\nfee: 50\nqty: 5\n!end\n")
    assert job, out
    assert "approver" in "\n".join(lines(out, "fields (") + lines(out, "ask:")), out[
        :900
    ]
    rc, out = set_(root, job, "!turn 2\napprover: Bob Lim\n!end\n")
    assert "rejected" not in out, out[:500]
    rc, out, _ = run(root, ["finish", job, "--no-pdf"])
    assert rc == 0, out[:500]
    assert any("approved by Bob Lim" in p for p in final_text(root))


@pytest.mark.req("ENG-3", "GEN-5")
def test_rv3_a_small_order_never_asks_for_the_approver(tmp_path):
    """RV3 with fee 1 and qty 1 approver is not asked and sending it is rejected as not used."""
    root = project(tmp_path, "rv3s", COMPUTED_BODY, COMPUTED_OV)
    job, rc, out = start(root, "p", "!turn 1\nfee: 1\nqty: 1\n!end\n")
    assert job, out
    assert "approver" not in "\n".join(lines(out, "ask:")), out[:600]
    rc, out = set_(root, job, "!turn 2\napprover: Bob Lim\n!end\n")
    # today's wording is "hidden until this is answered", not "not used"
    assert re.search(r"rejected: .*approver", out), out[:500]
    rc, out, _ = run(root, ["finish", job, "--no-pdf"])
    assert rc == 0, out[:400]


@pytest.mark.req("ENG-3")
@pytest.mark.parametrize("fee,qty,large", [(50, 5, True), (1, 1, False)])
def test_rv3_twin_a_computed_condition_with_no_field_behind_it_renders_both_ways(
    tmp_path, fee, qty, large
):
    """RV3 twin: `{%p if total > 100 %}Large order.` with no field behind it renders both ways."""
    body = [
        "{{ fee }} {{ qty }}",
        "{%p if total > 100 %}",
        "Large order.",
        "{%p endif %}",
        "End.",
    ]
    ov = DRAFT + "fields:\n  fee: {type: number}\n  qty: {type: number}\n"
    ov += 'computed:\n  total: "fee * qty"\n'
    root = project(tmp_path, f"rv3t{fee}", body, ov)
    rc, out, err = fill(root, f"fee: {fee}\nqty: {qty}\n")
    assert rc == 0, out[:400]
    assert ("Large order." in final_text(root)) is large


# ----------------------------------------------------------------------- RV4


@pytest.mark.xfail(
    strict=True, reason="RV4: a number compared with a string literal lints clean"
)
@pytest.mark.req("ENG-4")
@pytest.mark.parametrize(
    "name,cond",
    [
        ("len", "parties|length == '1'"),
        ("loop", None),
        ("inlist", "name|length in ['3','4']"),
    ],
)
def test_rv4_a_number_compared_with_a_string_is_tpl027(tmp_path, name, cond):
    """RV4 `parties|length == '1'`, `loop.index == '1'`, `name|length in ['3','4']`: lint reports TPL027."""
    if name == "loop":
        body = [
            "{%p for p in parties %}",
            "{{ p.name }}{% if loop.index == '1' %} lead{% endif %}",
            "{%p endfor %}",
        ]
    elif name == "len":
        body = [
            "{%p for p in parties %}",
            "{{ p.name }}",
            "{%p endfor %}",
            f"{{%p if {cond} %}}",
            "Single.",
            "{%p endif %}",
        ]
    else:
        body = ["{{ name }}", f"{{%p if {cond} %}}", "Short.", "{%p endif %}"]
    root = project(tmp_path, f"rv4{name}", body)
    rc, out, err = run(root, ["lint", "p"])
    assert "TPL027" in out, out[:600]


@pytest.mark.req("ENG-4")
def test_rv4_twin_numeric_comparisons_compile_clean_and_render(tmp_path):
    """RV4 twin: `parties|length == 1` and `loop.index == 1` compile clean and render."""
    body = [
        "{%p for p in parties %}",
        "{{ p.name }}{% if loop.index == 1 %} lead{% endif %}",
        "{%p endfor %}",
        "{%p if parties|length == 1 %}",
        "Single.",
        "{%p endif %}",
    ]
    root = project(tmp_path, "rv4t", body)
    rc, out, err = run(root, ["lint", "p"])
    assert "TPL027" not in out
    rc, out, err = fill(root, "parties:\n  - name: Solo\n")
    assert rc == 0, out[:400]
    text = final_text(root)
    assert "Solo lead" in text and "Single." in text


# ----------------------------------------------------------------------- RV5

PENDING_OV = DRAFT + "fields:\n  bank_account: {may_stay_pending: true}\n"
PENDING_BODY = ["Client: {{ client }}", "Bank account: {{ bank_account }}"]
PENDING_BODY_IN = (
    "!turn 1\nclient: Acme\n!pending bank_account: client will send it\n!end\n"
)


@pytest.mark.req("ENG-2", "GEN-4")
@pytest.mark.parametrize(
    "may_stay",
    [
        pytest.param(
            True,
            marks=pytest.mark.xfail(
                strict=True,
                reason="RV5: a may_stay_pending value renders into a final document",
            ),
        ),
        False,
    ],
)
def test_rv5_a_final_finish_is_refused_while_a_value_is_pending(tmp_path, may_stay):
    """RV5 `finish` without --draft is refused (exit 3, nothing rendered) while any value is pending."""
    ov = PENDING_OV if may_stay else DRAFT
    root = project(tmp_path, f"rv5{may_stay}", PENDING_BODY, ov)
    job, rc, out = start(root, "p", PENDING_BODY_IN)
    assert job, out
    rc, out, _ = run(root, ["finish", job, "--no-pdf"])
    assert rc == 3, (rc, out[:500])
    assert not outs(root), "a document was rendered while a value was pending"


@pytest.mark.req("ENG-2", "GEN-4")
def test_rv5_twin_a_draft_finish_marks_the_pending_value_and_says_so(tmp_path):
    """RV5 twin: `finish --draft` renders _DRAFT with the [PENDING: ...] marker and the response and record say so."""
    root = project(tmp_path, "rv5d", PENDING_BODY, PENDING_OV)
    job, rc, out = start(root, "p", PENDING_BODY_IN)
    rc, out, _ = run(root, ["finish", job, "--draft", "--no-pdf"])
    assert rc == 0, out[:500]
    drafts = outs(root, "*_DRAFT.docx")
    assert drafts and any("[PENDING:" in p for p in doc_paras(drafts[0]))
    assert "pending" in out.lower(), out[:600]
    rec = (root / "output" / job / "record.md").read_text("utf-8")
    assert "pending" in rec.lower()


# ----------------------------------------------------------------------- RV6


def _drafted_job(root):
    job, rc, out = start(root, "p", "!turn 1\nclient: Acme\n!end\n")
    rc, out, _ = run(root, ["finish", job, "--draft", "--no-pdf"])
    assert rc == 0, out
    return job, root / "output" / job


@pytest.mark.xfail(
    strict=True, reason="RV6: finish deletes user files that start with the job stem"
)
@pytest.mark.req("GEN-4", "ENG-5")
def test_rv6_finish_leaves_the_users_own_files_in_the_job_folder(tmp_path):
    """RV6 files named `<stem>_DRAFT - client comments.docx` and `<stem> signed.pdf` survive the next `finish`."""
    root = project(tmp_path, "rv6", ["Client: {{ client }}", "Note: {{ note }}"])
    job, jd = _drafted_job(root)
    mine = jd / f"{job}_DRAFT - client comments.docx"
    signed = jd / f"{job} signed.pdf"
    mine.write_bytes(next(jd.glob("*_DRAFT.docx")).read_bytes())
    signed.write_bytes(b"%PDF-1.4 user scan")
    set_(root, job, "!turn 2\nnote: hello\n!end\n")
    rc, out, _ = run(root, ["finish", job, "--no-pdf"])
    assert rc == 0, out[:500]
    assert mine.exists(), "the user's edited copy was deleted"
    assert signed.exists(), "the user's signed scan was deleted"


@pytest.mark.req("GEN-4", "ENG-5")
def test_rv6_twin_an_interrupted_renders_stale_file_is_still_removed(tmp_path):
    """RV6 twin: a stale `<stem>.txt` not in job.outputs is removed or overwritten, and the response says so."""
    root = project(tmp_path, "rv6t", ["Client: {{ client }}", "Note: {{ note }}"])
    job, jd = _drafted_job(root)
    set_(root, job, "!turn 2\nnote: hello\n!end\n")
    stale = next(jd.glob("*_DRAFT.txt")).name.replace("_DRAFT", "")
    (jd / stale).write_text("stale text from an interrupted render", encoding="utf-8")
    rc, out, _ = run(root, ["finish", job, "--no-pdf"])
    assert rc == 0, out[:500]
    target = jd / stale
    assert (not target.exists()) or "stale text" not in target.read_text("utf-8")
    assert re.search(r"interrupt|left by|removed|recover", out, re.I), out[:600]


# ----------------------------------------------------------------------- RV7

DUP_RULES = (
    DRAFT
    + "fields:\n  fee_amount: {type: money, currency: SGD}\n"
    + "rules:\n  - id: end_after_start\n    check: end_date >= start_date\n"
    + '    message: "The end date cannot be before the start date."\n    severity: error\n'
    + "rules:\n  - id: fee_cap\n    check: fee_amount <= 100000\n"
    + '    message: "Fee above the cap."\n    severity: error\n'
)
MERGED_RULES = (
    DRAFT
    + "fields:\n  fee_amount: {type: money, currency: SGD}\n"
    + "rules:\n  - id: end_after_start\n    check: end_date >= start_date\n"
    + '    message: "The end date cannot be before the start date."\n    severity: error\n'
    + "  - id: fee_cap\n    check: fee_amount <= 100000\n"
    + '    message: "Fee above the cap."\n    severity: error\n'
)
RULE_BODY = ["Start {{ start_date }} end {{ end_date }} fee {{ fee_amount }}."]
BAD_DATES = "start_date: 2027-06-01\nend_date: 2027-01-01\nfee_amount: 500\n"


@pytest.mark.xfail(
    strict=True,
    reason="RV7: a duplicate top-level key in coquill.yaml silently replaces the first",
)
@pytest.mark.req("ENG-3", "ENG-5")
def test_rv7_a_duplicate_key_in_the_overlay_is_a_lint_error_and_fill_refuses(tmp_path):
    """RV7 a duplicate key in coquill.yaml (two top-level `rules:` blocks) is a lint error and `fill` refuses."""
    root = project(tmp_path, "rv7", RULE_BODY, DUP_RULES)
    rc, out, err = run(root, ["lint", "p"])
    assert rc != 0 or lines(out, "error"), out[:500]
    rc, out, err = fill(root, BAD_DATES)
    assert rc != 0
    assert not outs(root), "a document was written from an overlay with a duplicate key"


@pytest.mark.xfail(
    strict=True, reason="RV7: a duplicate key in an answers file is silently last-wins"
)
@pytest.mark.req("ENG-3", "ENG-5")
def test_rv7_a_duplicate_key_in_an_answers_file_is_refused(tmp_path):
    """RV7 a duplicate key in an answers file is refused."""
    root = project(tmp_path, "rv7a", ["Client: {{ client }}"])
    rc, out, err = fill(root, "client: Acme Pte Ltd\nclient: Beta Ltd\n")
    assert rc != 0, out[:400]
    assert not outs(root)


@pytest.mark.req("ENG-3", "ENG-5")
def test_rv7_twin_one_merged_rules_block_fires_the_rule(tmp_path):
    """RV7 twin: the same overlay with one merged `rules:` block fires the rule."""
    root = project(tmp_path, "rv7t", RULE_BODY, MERGED_RULES)
    rc, out, err = fill(root, BAD_DATES)
    assert rc != 0, out[:400]
    assert "end date cannot be before" in out
    assert not outs(root)


# ----------------------------------------------------------------------- RV8

ADDR_BODY = ["Client: {{ client }}", "Address: {{ address }}", "Contact: {{ contact }}"]


def _batch(root, csv: str):
    (root / "rows.csv").write_text(csv, encoding="utf-8")
    return run(root, ["batch", "p", "--rows", str(root / "rows.csv"), "--no-pdf"])


@pytest.mark.xfail(
    strict=True,
    reason="RV8: extra cells are dropped and the row fills with shifted columns",
)
@pytest.mark.req("GEN-11", "ENG-5")
def test_rv8_a_row_with_more_cells_than_the_header_is_a_failed_row(tmp_path):
    """RV8 a row with more cells than the header (unquoted comma in Acme, Inc.) is a failed row naming the count."""
    root = project(tmp_path, "rv8", ADDR_BODY)
    rc, out, err = _batch(
        root, "client,address,contact\nAcme, Inc.,1 Marina Road,Jane Tan\n"
    )
    assert rc != 0, out[:500]
    assert re.search(r"\b4\b", out) and re.search(r"\b3\b", out), out[:600]
    assert not outs(root), "a shifted row was filled"


@pytest.mark.xfail(strict=True, reason="RV8: a duplicate header column is last-wins")
@pytest.mark.req("GEN-11", "ENG-5")
def test_rv8_a_header_naming_a_field_twice_is_refused(tmp_path):
    """RV8 a header naming a field twice is refused."""
    root = project(tmp_path, "rv8d", ADDR_BODY)
    rc, out, err = _batch(
        root, "client,address,contact,client\nAcme,1 Marina Road,Jane Tan,Zeta\n"
    )
    assert rc != 0, out[:500]
    assert not outs(root)


@pytest.mark.req("GEN-11", "ENG-5")
def test_rv8_twin_a_quoted_comma_row_fills_and_prints_the_name(tmp_path):
    """RV8 twin: the quoted "Acme, Inc." row fills and prints Acme, Inc."""
    root = project(tmp_path, "rv8t", ADDR_BODY)
    rc, out, err = _batch(
        root, 'client,address,contact\n"Acme, Inc.",1 Marina Road,Jane Tan\n'
    )
    assert rc == 0, out[:500]
    docs = [d for d in outs(root) if "_DRAFT" not in d.name] or outs(root)
    assert docs and "Client: Acme, Inc." in doc_paras(docs[0])


# ----------------------------------------------------------------------- RV9

CACHE_BODY = [
    "Start {{ start }} end {{ end }} signed {{ signing_date }}.",
    "{%p if end == signing_date %}",
    "Ends on signing.",
    "{%p endif %}",
    "{%p if start == end %}",
    "One-day term.",
    "{%p endif %}",
    "Done.",
]
CACHE_ANS = "start: 1 Jan 2027\nend: 2027-01-01\nsigning_date: 1 January 2027\n"


@pytest.mark.xfail(
    strict=False,
    reason="RV9 residual: needs a stale cache written by an older compiler",
)
@pytest.mark.req("ENG-1", "ENG-4")
def test_rv9_a_cache_from_another_compiler_is_not_trusted(tmp_path):
    """RV9 a compiled.json whose stored field types an older compiler left is ignored or rebuilt by the next fill."""
    root = project(tmp_path, "rv9", CACHE_BODY)
    rc, out, err = fill(root, CACHE_ANS)
    assert rc == 0, out[:400]
    good = [p for p in final_text(root)]
    cache = root / "templates/p/.coquill/compiled.json"
    assert cache.exists(), "the compile left no cache to tamper with"
    data = json.loads(cache.read_text("utf-8"))
    for spec in data["fields"].values():
        if spec.get("type") == "date":
            spec["type"] = "text"
    cache.write_text(json.dumps(data), encoding="utf-8")
    shutil.rmtree(root / "output")
    (root / "output").mkdir()
    rc, out, err = fill(root, CACHE_ANS)
    assert rc == 0, out[:400]
    assert final_text(root) == good, "a stale cache changed the rendered document"


# ---------------------------------------------------------------------- RV10


@pytest.mark.xfail(
    strict=False,
    reason="owner decision: an overlay edited after approval does not drop the status",
)
@pytest.mark.req("ENG-18", "AUT-9")
def test_rv10_an_overlay_edited_after_approval_drops_the_approved_status(tmp_path):
    """RV10 approval binds the template hash only: editing the overlay after approval must drop `ready`."""
    body = ["Governing law: {{ law }}."]
    root = project(tmp_path, "rv10", body, "coquill: 3\n")
    sha = hashlib.sha256((root / "templates/p/t.docx").read_bytes()).hexdigest()

    def overlay(label: str, rule: bool) -> str:
        t = (
            f'coquill: 3\nmeta:\n  status: ready\n  approved: {{by: "A. Reviewer", on: "2026-11-30", template_sha256: "{sha}"}}\n'
            f'fields:\n  law:\n    display: label\n    choices:\n      sg: {{label: "{label}"}}\n'
            '      en: {label: "the laws of England and Wales"}\n'
        )
        if rule:
            t += (
                "rules:\n  - id: only_sg\n    check: law == 'sg'\n"
                '    message: "Only Singapore law is approved."\n    severity: error\n'
            )
        return t

    ov = root / "templates/p/coquill.yaml"
    ov.write_text(overlay("the laws of Singapore", True), encoding="utf-8")
    rc, out, err = run(root, ["lint", "p"])
    assert rc == 0, out[:400]
    ov.write_text(overlay("the laws of the State of Delaware", False), encoding="utf-8")
    rc, out, err = fill(root, "law: en\n")
    assert rc != 0 or "approval" in out.lower() or "draft" in out.lower(), out[:600]


# ---------------------------------------------------------------------- RV11


@pytest.mark.xfail(
    strict=True, reason="RV11: replay reports the missing file but exits 0"
)
@pytest.mark.req("GEN-4", "ENG-5")
def test_rv11_finish_on_a_done_job_whose_docx_was_deleted_fails(tmp_path):
    """RV11 `finish` on a done job whose docx was deleted exits non-zero."""
    root = project(tmp_path, "rv11", ["Client: {{ client }}"])
    job, rc, out = start(root, "p", "!turn 1\nclient: Acme\n!end\n")
    rc, out, _ = run(root, ["finish", job, "--no-pdf"])
    assert rc == 0, out
    (root / "output" / job / f"{job}.docx").unlink()
    rc, out, _ = run(root, ["finish", job, "--no-pdf"])
    assert rc != 0, out[:500]


@pytest.mark.req("GEN-4", "ENG-5")
def test_rv11_twin_the_normal_replay_exits_zero(tmp_path):
    """RV11 twin: the normal replay of a done job exits 0."""
    root = project(tmp_path, "rv11t", ["Client: {{ client }}"])
    job, rc, out = start(root, "p", "!turn 1\nclient: Acme\n!end\n")
    run(root, ["finish", job, "--no-pdf"])
    rc, out, _ = run(root, ["finish", job, "--no-pdf"])
    assert rc == 0, out[:400]
    assert "replayed" in out
