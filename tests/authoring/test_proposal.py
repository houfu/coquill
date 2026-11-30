"""WP-H: the S2 proposal table (AUT-4): candidates, the model's rows
(checked, never trusted), changed rows, Markdown and paging."""

from __future__ import annotations

import pytest

from coquill_engine.authoring import proposal as prop
from coquill_engine.errors import GrammarError
from coquill_engine.schema.authoring import Signal
from test_align_support import bracket, make_ws, model_from_texts

NOW = "2026-12-01T10:00:00Z"

FORM = [
    "MUTUAL NON-DISCLOSURE AGREEMENT",
    "This Agreement is made on [date] between [Supplier Name] and the Client.",
    "The Supplier shall keep the information confidential.",
    "See [2020] SGCA 1 for the leading case.",
    "Governing law: [Singapore/England].",
]


def _form_model():
    sig = {
        1: [
            bracket(FORM[1], "[date]"),
            bracket(FORM[1], "[Supplier Name]"),
        ],
        3: [bracket(FORM[3], "[2020]", shape="excluded")],
        4: [
            bracket(FORM[4], "[Singapore/England]", shape="alternatives"),
            Signal(kind="xref_field", span=[0, 3], text="Gov"),
        ],
    }
    return model_from_texts("src1", FORM, sig)


@pytest.fixture
def ws(tmp_path):
    w = make_ws(tmp_path, [_form_model()])
    prop.build_candidates(w)
    return w


@pytest.mark.req("AUT-4")
def test_single_precedent_proposes_only_signalled_spans(ws):
    """§5.4a: one source -> only spans with a signal; citations and
    cross-references excluded; every row unknown, code-proposed, with
    evidence, marked single-source."""
    table = prop.load_table(ws)
    quotes = [r.quote for r in table.rows]
    assert quotes == ["[date]", "[Supplier Name]", "[Singapore/England]"]
    for r in table.rows:
        assert r.klass == "unknown"
        assert r.decision is None
        assert r.proposed_by == "code"
        assert r.single_source
        assert r.evidence and r.evidence[0].signal.startswith("bracket")
    assert table.rows[2].questions == ["Q1", "Q7"]  # alternatives: option? list?
    assert (ws.dir / "candidates.json").is_file()
    assert (ws.dir / "proposal.md").is_file()


@pytest.mark.req("AUT-4")
def test_model_rows_are_proposals_never_decisions(ws):
    body = {
        "rows": [
            {
                "candidate": "C001",
                "class": "variable",
                "name": "agreement_date",
                "type": "date",
                "questions": [],
            },
            {"candidate": "C002", "class": "option", "name": "supplier_name"},
            {
                "candidate": "C003",
                "class": "variable",
                "name": "x",
                "decision": "accept",
            },
            {"candidate": "C003", "class": "option", "wording": {"true": "made up"}},
            {"candidate": "C003", "by": "Jane Tan"},
        ]
    }
    table, lines = prop.record_proposals(ws, body, now=NOW)
    status = [ln.status for ln in lines]
    assert status == ["accepted", "accepted", "rejected", "rejected", "rejected"]
    assert "only the author decides" in lines[2].reason
    r1, r2, r3 = table.rows
    assert (r1.klass, r1.proposed_name, r1.proposed_by) == (
        "variable",
        "agreement_date",
        "model",
    )
    assert r2.klass == "option"  # proposed class lands as a proposal ...
    assert all(r.decision is None for r in table.rows)  # ... never a decision
    assert r1.questions == ["Q4", "Q6", "Q8"]  # code's floor survives questions: []
    assert r3.klass == "unknown"
    assert prop.gate1(ws)[0] is False


@pytest.mark.req("AUT-4", "AUT-14")
def test_invalid_or_duplicate_names_are_refused(ws):
    body = {
        "rows": [
            {"candidate": "C001", "name": "<role>_name"},
            {"candidate": "C001", "name": "Supplier Name"},
            {"candidate": "C001", "name": "loop"},
            {"candidate": "C001", "name": "supplier_name"},
            {"candidate": "C002", "name": "supplier_name"},
            {"candidate": "C002", "name": "supplier_name", "linked_to": ["R001"]},
        ]
    }
    _, lines = prop.record_proposals(ws, body, now=NOW)
    assert [ln.status for ln in lines] == [
        "rejected",
        "rejected",
        "rejected",
        "accepted",
        "rejected",
        "accepted",
    ]
    assert "already proposed for R001" in lines[4].reason


@pytest.mark.req("AUT-4")
def test_where_rows_need_evidence(ws):
    """A row the model places itself needs a signal (one source) or a
    difference (several) at that span; the model cannot vouch for it, nor
    pass it off as the author's."""
    where = {"paragraph": "src1/body/0002", "span": ["4", "12"]}
    body = {
        "rows": [
            {"where": where, "class": "variable", "name": "supplier_role"},
            {"where": where, "name": "supplier_role", "added_by": "author"},
            {
                "where": {"paragraph": "src1/body/0001", "span": ["41", "56"]},
                "name": "supplier_name",
            },
            {"where": {"paragraph": "src1/body/0099", "span": ["0", "1"]}},
            {"where": {"paragraph": "src1/body/0001", "span": ["40", "99"]}},
        ]
    }
    table, lines = prop.record_proposals(ws, body, now=NOW)
    assert [ln.status for ln in lines] == [
        "rejected",
        "rejected",
        "accepted",
        "rejected",
        "rejected",
    ]
    assert "only spans that carry a signal" in lines[0].reason
    assert "unknown keys ['added_by']" in lines[1].reason
    # a where row on a signalled span updates that row (no duplicate)
    assert table.rows[1].proposed_name == "supplier_name"
    assert len(table.rows) == 3
    assert all(r.evidence for r in table.rows)


@pytest.mark.req("AUT-4")
def test_body_shape_errors_refuse_the_whole_body(ws):
    for body in ({"rows": "all"}, {"rows": [], "accept_all": "true"}, ["x"]):
        with pytest.raises(GrammarError):
            prop.record_proposals(ws, body, now=NOW)


@pytest.mark.req("AUT-4")
def test_changed_rows_are_marked_and_must_be_decided_again(ws):
    prop.record_proposals(
        ws,
        {
            "rows": [
                {"candidate": "C001", "class": "variable", "name": "agreement_date"}
            ]
        },
        now=NOW,
    )
    answers = {q: "yes" for q in ("Q4", "Q6", "Q8")}
    prop.record_decisions(
        ws,
        {"decisions": {"R001": {"action": "accept", "answers": answers}}},
        by="Jane Tan",
        now=NOW,
    )
    t = prop.load_table(ws)
    assert t.rows[0].decision.by == "Jane Tan" and not t.rows[0].changed
    rev = t.revision
    t, _ = prop.record_proposals(
        ws, {"rows": [{"candidate": "C001", "name": "effective_date"}]}, now=NOW
    )
    assert t.rows[0].changed and t.revision == rev + 1
    _, gaps = prop.gate1(ws)
    assert {
        "field": "R001",
        "reason": "changed since your decision; decide it again",
    } in gaps
    prop.record_decisions(
        ws,
        {"decisions": {"R001": {"action": "accept", "answers": answers}}},
        by="Jane Tan",
        now=NOW,
    )
    assert not prop.load_table(ws).rows[0].changed
    assert "CHANGED" not in (ws.dir / "proposal.md").read_text(encoding="utf-8")


@pytest.mark.req("AUT-4")
def test_rerunning_propose_keeps_row_ids_and_decisions(ws):
    prop.record_decisions(ws, {"decisions": {"R002": "reject"}}, by="J", now=NOW)
    before = [(r.id, r.where.span) for r in prop.load_table(ws).rows]
    _, table = prop.build_candidates(ws)
    assert [(r.id, r.where.span) for r in table.rows] == before
    assert table.rows[1].decision.action == "reject"
    assert not table.rows[1].changed


@pytest.mark.req("AUT-4")
def test_markdown_has_fixed_columns_label_inline_escaping_and_pages(tmp_path):
    texts = ["Clause | one [a]"] + [f"Line {k}: [v{k}]" for k in range(30)]
    sig = {0: [bracket(texts[0], "[a]")]}
    sig.update({k + 1: [bracket(texts[k + 1], f"[v{k}]")] for k in range(30)})
    w = make_ws(tmp_path, [model_from_texts("src1", texts, sig)])
    _, table = prop.build_candidates(w)
    full = prop.render_markdown(table)
    head = next(ln for ln in full.splitlines() if ln.startswith("| Row"))
    for col in (
        "Where",
        "Class",
        "Name",
        "Type",
        "Evidence",
        "Occ.",
        "Linked",
        "Questions",
        "By",
        "Decision",
    ):
        assert f"| {col} |" in head
    assert "Clause \\| one **[[a]]**" in full  # pipe escaped, label inline
    assert full.count("\n| R0") == 31
    page2 = prop.render_markdown(table, page=2, page_size=10)
    assert "Page 2/4." in page2
    assert page2.count("\n| R0") == 10
    assert "no accept-all" in page2


@pytest.mark.req("AUT-4")
def test_bracketed_form_from_package_g_extract(tmp_path):
    """Package G's planted form: signalled spans only; citations, editorial
    brackets and cross-reference results are never proposed; two signals on
    one span make one row with both pieces of evidence."""
    pytest.importorskip("lxml")
    from test_align_support import REPO, build_real

    form = REPO / "tests" / "authoring" / "fixtures" / "bracketed_form.docx"
    if not form.is_file():
        pytest.skip("package G's bracketed form is not there yet")
    w = make_ws(tmp_path, [build_real(form, "src1")])
    _, table = prop.build_candidates(w)
    quotes = [r.quote for r in table.rows]
    for never in ("[2099]", "[12]", "[t]", "[sic]", "2"):
        assert never not in quotes
    assert not any(r.evidence[0].paragraph_id == "src1/body/0012" for r in table.rows)
    singapore = [
        r
        for r in table.rows
        if r.evidence[0].paragraph_id == "src1/body/0002" and r.quote == "[Singapore]"
    ]
    assert len(singapore) == 1
    assert {e.signal for e in singapore[0].evidence} == {"bracket:default", "comment"}
    assert all(r.single_source and r.klass == "unknown" for r in table.rows)
    assert any(q.startswith("[Drafting Note: Delete clause 3") for q in quotes)
