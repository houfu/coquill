"""``explain`` stays within the budget whatever the field (PO3): a long
choice list is paged, with the exact count left and the call for the next
page; a short one prints every option. The fields ``explain`` names are
those the interview has already named (no field behind an unreached gate
appears that the first response did not list)."""

from __future__ import annotations

import re

import pytest

INDEX = "fields (* required, = filled, ? pending, ~ confirm, - skipped)"


def choice_pack(d_kit, root, n: int):
    pack = root / "templates" / "c"
    docx = d_kit.docx(
        pack / "c.docx",
        [
            "{%p if seat == 'c00' %}",
            "Seat one.",
            "{%p endif %}",
            "Name {{ person }}",
        ],
    )
    choices = "\n".join(
        f'      c{k:02d}: {{label: "Centre number {k} xxxxxxxxxxxxxx", '
        f'help: "Adds the model clause of centre {k}"}}'
        for k in range(n)
    )
    (pack / "coquill.yaml").write_text(
        "coquill: 3\nmeta:\n  display_name: Cards\n  status: ready\n"
        f'  approved: {{by: "V", on: 2026-11-30, template_sha256: "{d_kit.sha(docx)}"}}\n'
        "fields:\n  seat:\n    label: Seat\n    help: Seat help text.\n"
        "    choices:\n" + choices + "\n",
        encoding="utf-8",
    )


@pytest.mark.req("T2", "GEN-1")
def test_explain_pages_a_choice_with_200_options(tmp_path, d_kit):
    root = tmp_path / "p"
    (root / "output").mkdir(parents=True)
    choice_pack(d_kit, root, 200)
    eng = d_kit.Engine(root)
    job = eng("start", "c").job
    first = eng("explain", job, "seat")  # the kit asserts <= 1,100 tokens
    assert first.tokens <= 1100
    shown = first.line("choices").split(" | ")
    note = shown[-1]
    m = re.fullmatch(
        r"\(page 1/(\d+): options 1-(\d+) of 200; (\d+) more: "
        + re.escape(f"explain {job} seat@2")
        + r"\)",
        note,
    )
    assert m, note
    pages, last, more = (int(g) for g in m.groups())
    assert last == len(shown) - 1 and last + more == 200
    # every option is reachable, page by page, each response in budget
    seen = shown[:-1]
    for page in range(2, pages + 1):
        r = eng("explain", job, f"seat@{page}")
        assert r.tokens <= 1100
        part = r.line("choices").split(" | ")
        seen += part[:-1]
    assert [c.split(" ")[0] for c in seen] == [f"c{k:02d}" for k in range(200)]
    assert part[-1].startswith(f"(page {pages}/{pages}: options ")
    assert "more:" not in part[-1]


@pytest.mark.req("T2", "GEN-1")
def test_explain_of_a_short_choice_prints_every_option(tmp_path, d_kit):
    root = tmp_path / "p"
    (root / "output").mkdir(parents=True)
    choice_pack(d_kit, root, 3)
    eng = d_kit.Engine(root)
    job = eng("start", "c").job
    r = eng("explain", job, "seat")
    assert r.line("choices") == (
        "c00 (Centre number 0 xxxxxxxxxxxxxx) | c01 (Centre number 1 xxxxxxxxxxxxxx)"
        " | c02 (Centre number 2 xxxxxxxxxxxxxx)"
    )
    assert r.line("help") == "Seat help text."


def _names(line: str) -> set[str]:
    return {
        re.match(r"[A-Za-z_][A-Za-z0-9_]*", e.strip()).group(0)
        for e in line.split(" | ")
        if e.strip() and not e.strip().startswith("+")
    }


@pytest.mark.req("GEN-1")
def test_explain_names_only_fields_the_interview_has_named(tmp_path, d_kit):
    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)
    start = eng("start", "small")
    job = start.job
    named = _names(start.line(INDEX))
    hidden = {h.split(" (")[0] for h in start.line("hidden").split(", ")}
    assert "seat_city" in hidden and "seat_city" not in named
    for field in ("governing_law", "milestones", "client_name"):
        r = eng("explain", job, field)
        assert _names(r.line(INDEX)) <= named  # nothing behind an unreached gate
        assert r.line("hidden") is None
    # a list: the item fields explain names are the index's own
    lst = eng("explain", job, "milestones")
    in_index = re.search(r"milestones:list\[0\]\{([^}]*)\}", start.line(INDEX))
    index_items = (
        [a.rstrip("*") for a in in_index.group(1).split(",")] if in_index else None
    )
    help_items = re.findall(r"(\w+) \((?:\w+), (?:required|optional)", lst.line("help"))
    if index_items is not None:
        assert help_items == index_items
    assert help_items == ["title", "due_date"]
