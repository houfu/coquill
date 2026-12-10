"""T2, T4a and GEN-2 through the real CLI, on the cases an independent
verifier found where the tuned fixtures hid failures:

* a large choice field whose card crowded the index out (K = 6/10/20/30);
* 120 fields and 40-character names, where even bare names cannot all fit;
* the review table with 20-, 40- and 75-character values (pages and calls);
* list item fields named up front; the table's source column for something
  nobody supplied; a done job's outputs on ``status <job>``.
"""

from __future__ import annotations

import re
from pathlib import Path

import _realcli as R
import pytest

from coquill_engine.protocol import budget as B

INDEX = "fields (* required, = filled, ? pending, ~ confirm, - skipped)"


def listed_names(text: str) -> set[str]:
    line = next(x for x in text.splitlines() if x.startswith(INDEX + ":"))
    return {
        re.split(r"[:=?~\-*\[{]", part.strip(), maxsplit=1)[0]
        for part in line.split(": ", 1)[1].split(" | ")
        if not part.startswith("+")
    }


def all_names_via_fields(root: Path, job: str) -> set[str]:
    seen: set[str] = set()
    n = 1
    while True:
        out = R.run(root, "status", job, "--fields", str(n))
        assert out.code == 0, out.text
        assert B.estimate_tokens(out.text) <= B.INTERVIEW_BUDGET
        seen |= listed_names(out.text)
        if not out.lines("more"):
            return seen
        assert out.lines("more")[0] == f"more: status {job} --fields {n + 1}"
        n += 1


@pytest.mark.req("T2", "GEN-1", "GEN-3")
@pytest.mark.parametrize("k", [6, 10, 20, 30])
def test_big_choice_never_crowds_out_the_index(tmp_path, k):
    root, fields = R.project(tmp_path, choices=k)
    out = R.run(root, "start", "big80", body="!end\n")
    assert out.code == 0, out.text
    assert B.estimate_tokens(out.text) <= B.INTERVIEW_BUDGET
    assert set(fields) | {"seat"} <= listed_names(out.text)  # every name, all 81
    ask = next(x for x in out.lines("ask") if "(seat," in x)
    if k > B.CARD_MAX_OPTIONS:
        assert not any('"field":"seat"' in c for c in out.lines("card"))
        assert f"labels and help: explain {out.job} seat" in ask
    if k > B.ASK_CHOICES_LISTED:
        assert f"+{k - B.ASK_CHOICES_LISTED} more" in ask


@pytest.mark.req("T2", "GEN-1")
@pytest.mark.parametrize(
    "case", [{"n": 120}, {"width": 40}], ids=["120_fields", "40_char_names"]
)
def test_long_index_is_paged_never_a_dead_end(tmp_path, case):
    root, fields = R.project(tmp_path, **case)
    out = R.run(root, "start", "big80", body="!end\n")
    assert out.code == 0 and B.estimate_tokens(out.text) <= B.INTERVIEW_BUDGET
    shown = listed_names(out.text)
    if shown != set(fields):
        assert f"--fields 1 lists them all)" in out.text
    assert all_names_via_fields(root, out.job) == set(fields)
    card = R.run(root, "status", out.job)
    assert B.estimate_tokens(card.text) <= B.RESUME_CARD_BUDGET
    assert f"status {out.job} --fields 1 lists them all" in card.text


@pytest.mark.req("GEN-2")
def test_list_item_fields_named_in_the_index(tmp_path):
    root, _ = R.project(tmp_path, list_field=True)
    out = R.run(root, "start", "big80", body="!end\n")
    assert "repayments:list[0]{amount*,due_date*,note}*" in out.text
    assert B.estimate_tokens(out.text) <= B.INTERVIEW_BUDGET
    one = R.run(
        root,
        "set",
        out.job,
        body="!turn 2\nrepayments[+].amount: SGD 1,000\nrepayments[-1].due_date: 2027-01-05\n"
        "repayments[-1].note: first\n!end\n",
    )
    assert one.code == 0 and not one.lines("rejected"), one.text


def _answer(root: Path, job: str, fields: list[str], width: int) -> list[R.Out]:
    outs = []
    for c in range(8):
        lines = [
            f"{n}: " + (f"Answer {i} " + "v" * width)[:width]
            for i, n in enumerate(fields[c * 10 : c * 10 + 10], c * 10 + 1)
        ]
        outs.append(
            R.run(
                root,
                "set",
                job,
                body=f"!turn {c + 2}\n" + "\n".join(lines) + "\n!end\n",
            )
        )
    return outs


@pytest.mark.req("T4a", "T2", "GEN-4")
@pytest.mark.parametrize("width, pages", [(20, 1), (40, 2), (75, 2)])
def test_review_table_two_pages_up_to_75_character_values(tmp_path, width, pages):
    root, fields = R.project(tmp_path)
    calls = 2  # find + start
    job = R.run(root, "start", "big80", body="!end\n").job
    outs = _answer(root, job, fields, width)
    calls += len(outs)
    last = outs[-1]
    assert last.text.startswith("state: review")
    m = re.search(r"page 1/(\d+):", last.text)
    assert m and int(m.group(1)) == pages
    for o in outs:
        limit = B.TABLE_PAGE_BUDGET if "review (" in o.text else B.INTERVIEW_BUDGET
        assert B.estimate_tokens(o.text) <= limit
    for p in range(2, pages + 1):
        page = R.run(root, "status", job, "--table", str(p))
        assert f"page {p}/{pages}:" in page.text
        assert B.estimate_tokens(page.text) <= B.TABLE_PAGE_BUDGET
        calls += 1
    calls += 1  # finish
    assert calls <= 10 + 2  # ten user messages, plus two


@pytest.mark.req("GEN-4")
def test_table_source_empty_for_what_nobody_supplied(tmp_path):
    root, _ = R.project(tmp_path, list_field=True)
    job = R.run(root, "start", "big80", body="!end\n").job
    table = R.run(root, "status", job, "--table", "1")
    rows = [
        x for x in table.text.splitlines() if x.startswith("| ") and "Field" not in x
    ]
    unanswered = [r for r in rows if "(not answered)" in r or "(none)" in r]
    assert unanswered
    for r in unanswered:
        assert r.rstrip().endswith("|  |"), r  # empty source column


@pytest.mark.req("GEN-7", "GEN-10")
def test_status_lists_a_done_jobs_outputs(tmp_path):
    root, fields = R.project(tmp_path, n=4)
    job = R.run(root, "start", "big80", body="!end\n").job
    body = (
        "!turn 2\n"
        + "".join(f"{n}: value {i}\n" for i, n in enumerate(fields))
        + "!end\n"
    )
    assert R.run(root, "set", job, body=body).text.startswith("state: review")
    done = R.run(root, "finish", job, "--no-pdf")
    assert done.code == 0, done.text
    card = R.run(root, "status", job)
    assert card.text.startswith("state: done")
    assert any(
        x.startswith("outputs: docx ") for x in card.text.splitlines()
    ), card.text
