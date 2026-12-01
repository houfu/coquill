"""WP-H: S3 decisions and Gate 1 (AUT-4), and the plan it emits, on the
spike 1 consulting agreements extracted by package G."""

from __future__ import annotations

import json

import pytest

from coquill_engine.authoring import proposal as prop
from coquill_engine.errors import GrammarError
from coquill_engine.schema._base import loads
from coquill_engine.schema.authoring import TagPlan
from test_align_support import SPIKE1, build_real, make_ws

pytest.importorskip("lxml")

NOW = "2026-12-01T10:00:00Z"
ALL_Q = {
    **{q: "answered" for q in ("Q1", "Q2", "Q3", "Q4", "Q6", "Q7", "Q8")},
    "Q5": "only this one",
}


@pytest.fixture(scope="module")
def models():
    return [build_real(SPIKE1[0], "src1"), build_real(SPIKE1[1], "src2")]


@pytest.fixture
def ws(tmp_path, models):
    w = make_ws(tmp_path, models)
    prop.build_candidates(w)
    return w


def _row(ws, pred):
    return next(r for r in prop.load_table(ws).rows if pred(r))


def full_decisions(ws, overrides=None):
    """One decision line per row (never a bulk accept)."""
    table = prop.load_table(ws)
    out = {}
    base = prop.load_models(ws)[0]
    paras = prop._para_index([base])
    for r in table.rows:
        basis = prop.basis_of(r)
        lit = prop._row_literal(r, paras)
        if basis == "repeat":
            out[r.id] = {
                "action": "accept",
                "class": "variable",
                "type": "list",
                "name": "milestones",
                "answers": ALL_Q,
            }
        elif basis == "presence":
            out[r.id] = "reject"
        elif basis == "diff":
            name = {
                "Site survey": "milestones.title",
                "30 January": "milestones.due_date",
            }.get(lit, "v_" + r.id.lower())
            out[r.id] = {
                "action": "accept",
                "class": "variable",
                "name": name,
                "answers": ALL_Q,
            }
        else:
            out[r.id] = "reject"
    out.update(overrides or {})
    return out


@pytest.mark.req("AUT-4")
def test_gate1_cannot_pass_with_an_unknown_row(ws):
    """The acceptance criterion: an unknown row blocks Gate 1."""
    passed, gaps = prop.gate1(ws)
    assert not passed
    rows = {g["field"] for g in gaps} - {"(document)"}
    assert len(rows) == len(prop.load_table(ws).rows)
    assert not (ws.dir / "plan.json").exists()
    decisions = full_decisions(ws)
    first = next(iter(decisions))
    # accepted without a class: the row is still unknown
    decisions[first] = {"action": "accept", "answers": ALL_Q}
    prop.record_decisions(ws, {"decisions": decisions}, by="Jane Tan", now=NOW)
    passed, gaps = prop.gate1(ws)
    assert not passed
    assert [g["field"] for g in gaps] == [first]
    assert "class is unknown" in gaps[0]["reason"]
    decisions.pop(first)
    prop.record_decisions(ws, {"decisions": {first: "reject"}}, by="Jane Tan", now=NOW)
    assert prop.gate1(ws) == (True, [])
    assert (ws.dir / "plan.json").is_file()


@pytest.mark.req("AUT-4")
def test_no_bulk_accept_each_row_needs_its_own_line(ws):
    table, lines = prop.record_decisions(
        ws,
        {
            "decisions": {
                "all": "accept",
                "*": "accept",
                "R001-R005": "accept",
                "r001": "accept",
                "R999": "accept",
                "R001": "accept",
            }
        },
        by="Jane Tan",
        now=NOW,
    )
    assert [ln.status for ln in lines] == ["rejected"] * 5 + ["accepted"]
    assert sum(r.decision is not None for r in table.rows) == 1
    for body in (
        {"decisions": ["R001", "R002"]},
        {"decisions": "accept all"},
        {"accept_all": "true"},
        {"decisions": {"R001": "accept"}, "all": "x"},
    ):
        with pytest.raises(GrammarError):
            prop.record_decisions(ws, body, by="Jane Tan", now=NOW)
    with pytest.raises(GrammarError):
        prop.record_decisions(ws, {"decisions": {"R001": "accept"}}, by="", now=NOW)


@pytest.mark.req("AUT-4")
def test_a_difference_is_an_option_only_when_the_author_says_so(ws):
    """Hard rule 2: the model proposes the bank block as an option; a bare
    accept does not make it one."""
    bank = _row(ws, lambda r: prop.basis_of(r) == "presence" and "Bank" in r.quote)
    cand = bank.candidate_ids[0]
    prop.record_proposals(
        ws,
        {"rows": [{"candidate": cand, "class": "option", "name": "has_bank_details"}]},
        now=NOW,
    )
    wording = {"true": "4.1 Bank Transfer Details", "false": ""}
    d = full_decisions(
        ws, {bank.id: {"action": "accept", "wording": wording, "answers": ALL_Q}}
    )
    prop.record_decisions(ws, {"decisions": d}, by="Jane Tan", now=NOW)
    passed, gaps = prop.gate1(ws)
    assert not passed
    assert [g["field"] for g in gaps] == [bank.id]
    assert "hard rule 2" in gaps[0]["reason"]
    prop.record_decisions(
        ws,
        {
            "decisions": {
                bank.id: {
                    "action": "accept",
                    "class": "option",
                    "wording": wording,
                    "answers": ALL_Q,
                }
            }
        },
        by="Jane Tan",
        now=NOW,
    )
    assert prop.gate1(ws)[0]
    plan = loads(TagPlan, (ws.dir / "plan.json").read_text(encoding="utf-8"))
    e = next(e for e in plan.entries if e.row_id == bank.id)
    assert (e.op, e.block, e.paragraph_id, e.end_paragraph_id) == (
        "wrap_condition",
        "p",
        "src1/body/0036",
        "src1/body/0040",
    )
    assert e.tag == "{%p if has_bank_details %}"  # package I adds the endif
    assert e.wording_origin is None  # no added wording


@pytest.mark.req("AUT-4")
def test_option_needs_wording_for_every_branch_and_its_origin(ws):
    """Governing law as an inline option: wording for both branches; wording
    that is neither the base literal nor the row's evidence is added wording
    and must say who wrote it (even when it occurs elsewhere in a source)."""
    law = _row(
        ws,
        lambda r: r.evidence[0].paragraph_id == "src1/body/0047"
        and prop.basis_of(r) == "diff",
    )
    base = {
        "action": "accept",
        "class": "option",
        "name": "is_singapore_law",
        "answers": ALL_Q,
    }

    def decide(**extra):
        d = full_decisions(ws, {law.id: {**base, **extra}})
        prop.record_decisions(ws, {"decisions": d}, by="Jane Tan", now=NOW)
        return prop.gate1(ws)

    passed, gaps = decide(wording={"true": "Singapore"})
    assert not passed and "every branch: false" in gaps[0]["reason"]
    # the other precedent's wording is evidence, not added wording
    assert decide(wording={"true": "Singapore", "false": "the State of Oregon"})[0]
    for added in ("England and Wales", "the Consultant"):  # the second is in a source
        passed, gaps = decide(wording={"true": "Singapore", "false": added})
        assert not passed and "wording_origin" in gaps[0]["reason"], added
    assert decide(
        wording={"true": "Singapore", "false": "England and Wales"},
        wording_origin="model_accepted",
    )[0]
    plan = loads(TagPlan, (ws.dir / "plan.json").read_text(encoding="utf-8"))
    e = next(e for e in plan.entries if e.row_id == law.id)
    assert (e.op, e.literal, e.wording_origin) == (
        "wrap_variable",
        "Singapore",
        "model_accepted",
    )
    assert e.tag == (
        "{% if is_singapore_law %}Singapore{% else %}England and Wales{% endif %}"
    )
    # template syntax inside wording is refused outright
    _, lines = prop.record_decisions(
        ws,
        {
            "decisions": {
                law.id: {
                    **base,
                    "wording": {"true": "x", "false": "{{ 7*7 }}"},
                    "wording_origin": "author",
                }
            }
        },
        by="Jane Tan",
        now=NOW,
    )
    assert lines[0].status == "rejected"


@pytest.mark.req("AUT-4")
def test_absent_wording_for_a_paragraph_block_is_refused_not_misplanned(ws):
    bank = _row(ws, lambda r: prop.basis_of(r) == "presence" and "Bank" in r.quote)
    d = full_decisions(
        ws,
        {
            bank.id: {
                "action": "accept",
                "class": "option",
                "name": "has_bank_details",
                "answers": ALL_Q,
                "wording_origin": "author",
                "wording": {
                    "true": "4.1 Bank Transfer Details",
                    "false": "Payment shall be made by cheque.",
                },
            }
        },
    )
    prop.record_decisions(ws, {"decisions": d}, by="Jane Tan", now=NOW)
    passed, gaps = prop.gate1(ws)
    assert not passed and "cannot be planned yet" in gaps[0]["reason"]


@pytest.mark.req("AUT-4")
def test_a_row_without_evidence_is_refused(ws):
    prop.record_decisions(ws, {"decisions": full_decisions(ws)}, by="J", now=NOW)
    data = json.loads((ws.dir / "proposal.json").read_text(encoding="utf-8"))
    data["rows"][0]["evidence"] = []
    (ws.dir / "proposal.json").write_text(json.dumps(data), encoding="utf-8")
    passed, gaps = prop.gate1(ws)
    assert not passed
    assert {"field": data["rows"][0]["id"], "reason": "no evidence"} in gaps


@pytest.mark.req("AUT-4", "AUT-14")
def test_names_must_be_valid_and_unique_unless_linked(ws):
    d = full_decisions(ws)
    ids = [
        k for k, v in d.items() if isinstance(v, dict) and v["name"].startswith("v_")
    ]
    a, b = ids[0], ids[1]
    _, lines = prop.record_decisions(
        ws,
        {"decisions": {a: {"action": "rename", "name": "party1-name"}}},
        by="J",
        now=NOW,
    )
    assert lines[0].status == "rejected"
    d[a] = {**d[a], "name": "client_name"}
    d[b] = {**d[b], "name": "client_name"}
    prop.record_decisions(ws, {"decisions": d}, by="J", now=NOW)
    passed, gaps = prop.gate1(ws)
    assert not passed and {g["field"] for g in gaps} == {a, b}
    assert "link the rows" in gaps[0]["reason"]
    # linked rows (one value in two places) may share the name
    prop.record_proposals(
        ws,
        {
            "rows": [
                {
                    "candidate": prop.load_table(ws)
                    .rows[int(b[1:]) - 1]
                    .candidate_ids[0],
                    "linked_to": [a],
                }
            ]
        },
        now=NOW,
    )
    prop.record_decisions(ws, {"decisions": {b: d[b]}}, by="J", now=NOW)
    assert prop.gate1(ws)[0]


@pytest.mark.req("AUT-4", "AUT-11")
def test_plan_from_the_spike1_pair(ws, models):
    """The plan package I consumes: loops, item fields, every occurrence on
    request, literals equal to the base text at their spans."""
    date = _row(
        ws,
        lambda r: r.evidence[0].paragraph_id == "src1/body/0002"
        and prop.basis_of(r) == "diff",
    )
    sig_date = _row(
        ws,
        lambda r: r.evidence[0].paragraph_id == "src1/body/0053"
        and prop.basis_of(r) == "diff",
    )
    every = {**ALL_Q, "Q5": "every occurrence"}
    bank = _row(ws, lambda r: prop.basis_of(r) == "presence" and "Bank" in r.quote)
    ip = _row(ws, lambda r: prop.basis_of(r) == "presence" and "INTELL" in r.quote)
    law = _row(
        ws,
        lambda r: r.evidence[0].paragraph_id == "src1/body/0047"
        and prop.basis_of(r) == "diff",
    )
    d = full_decisions(
        ws,
        {
            date.id: {
                "action": "accept",
                "class": "variable",
                "name": "agreement_date",
                "answers": every,
            },
            bank.id: {
                "action": "accept",
                "class": "option",
                "name": "has_bank_details",
                "answers": ALL_Q,
                "wording": {"true": "4.1 Bank Transfer Details", "false": ""},
            },
            ip.id: {"action": "accept", "class": "artefact", "answers": ALL_Q},
            law.id: {
                "action": "accept",
                "class": "option",
                "name": "is_singapore_law",
                "answers": ALL_Q,
                "wording": {"true": "Singapore", "false": "England and Wales"},
                "wording_origin": "author",
            },
        },
    )
    prop.record_decisions(ws, {"decisions": d}, by="Jane Tan", now=NOW)
    passed, gaps = prop.gate1(ws)
    assert not passed  # "every occurrence" now overlaps the signature-date row
    assert {g["field"] for g in gaps} >= {date.id}
    assert any("overlaps" in g["reason"] for g in gaps)
    prop.record_decisions(ws, {"decisions": {sig_date.id: "reject"}}, by="J", now=NOW)
    assert prop.gate1(ws) == (True, [])

    plan = loads(TagPlan, (ws.dir / "plan.json").read_text(encoding="utf-8"))
    base = models[0]
    assert plan.base_source_id == "src1" and plan.base_sha256 == base.source_sha256
    text = {p.id: p.text for p in base.paragraphs}
    for e in plan.entries:
        if e.block == "inline" or e.op == "wrap_condition":
            assert text[e.paragraph_id][e.span[0] : e.span[1]] == e.literal
        assert e.expected_paragraph_text == text[e.paragraph_id]
    dates = [e for e in plan.entries if e.row_id == date.id]
    assert [(e.paragraph_id, e.tag) for e in dates] == [
        ("src1/body/0002", "{{ agreement_date }}"),
        ("src1/body/0053", "{{ agreement_date }}"),
    ]
    loop = [e for e in plan.entries if e.tag.startswith("{%p for")]
    assert [(e.op, e.paragraph_id, e.end_paragraph_id, e.block) for e in loop] == [
        ("wrap_condition", "src1/body/0019", "src1/body/0022", "p")
    ]
    assert loop[0].tag == "{%p for item in milestones %}"
    removed = [
        (e.paragraph_id, e.end_paragraph_id, e.literal.count("\n"))
        for e in plan.entries
        if e.op == "remove_alternative"
    ]
    assert removed == [
        ("src1/body/0023", "src1/body/0026", 3),
        ("src1/body/0027", "src1/body/0030", 3),
    ]
    ops = {e.row_id: (e.op, e.block) for e in plan.entries}
    assert ops[bank.id] == ("wrap_condition", "p")
    assert ops[ip.id] == ("remove_scaffolding", "p")
    assert ops[law.id] == ("wrap_variable", "inline")
    tags = {e.tag for e in plan.entries}
    assert "{{ item.title }}" in tags and "{{ item.due_date }}" in tags
    findings = prop.name_findings(prop.load_table(ws))
    assert all(f.severity.value != "error" for f in findings)

    # package I's tagger applies the plan, and its invariant check passes
    from coquill_engine.authoring import invariant, tagger

    out = ws.dir / "build" / "template.docx"
    out.parent.mkdir()
    tagger.apply_plan(SPIKE1[0], plan, out)
    report = invariant.check(SPIKE1[0], out, plan)
    assert report.result == "PASS", [c for c in report.checks if c.status != "PASS"]


def _items(n: int) -> list[str]:
    out = []
    for k in range(1, n + 1):
        out += [f"2.{k} Item {k}", f"   Note: note {k}", f"   Due: day {k}"]
    return out


@pytest.mark.req("AUT-4", "AUT-11")
def test_loop_unit_size_comes_from_the_group_not_the_counts(tmp_path):
    """4 units against 2: a gcd of paragraph counts would give a 6-paragraph
    'unit'; the group's own unit (3 paragraphs) is used."""
    from test_align_support import model_from_texts

    head, tail = ["AGREEMENT", "2. ITEMS"], ["3. END", "Signed."]
    m1 = model_from_texts("src1", head + _items(4) + tail)
    m2 = model_from_texts("src2", head + _items(2) + tail)
    w = make_ws(tmp_path, [m1, m2])
    prop.build_candidates(w)
    d = {}
    for r in prop.load_table(w).rows:
        if prop.basis_of(r) == "repeat":
            d[r.id] = {
                "action": "accept",
                "class": "variable",
                "type": "list",
                "name": "items",
                "answers": ALL_Q,
            }
        else:
            d[r.id] = "reject"
    prop.record_decisions(w, {"decisions": d}, by="J", now=NOW)
    assert prop.gate1(w) == (True, [])
    plan = loads(TagPlan, (w.dir / "plan.json").read_text(encoding="utf-8"))
    spans = [(e.op, e.paragraph_id[-2:], e.end_paragraph_id[-2:]) for e in plan.entries]
    assert spans == [
        ("wrap_condition", "02", "04"),
        ("remove_alternative", "05", "07"),
        ("remove_alternative", "08", "10"),
        ("remove_alternative", "11", "13"),
    ]


@pytest.mark.req("AUT-4", "AUT-11")
def test_rows_that_cannot_be_planned_are_refused(models, tmp_path):
    """A block only in the other source cannot be inserted by tagging; an
    item-field name needs an accepted repeated group; nothing accepted may
    silently produce no plan entry."""
    w = make_ws(tmp_path, [models[1], models[0]])  # Northwind as the base
    prop.build_candidates(w)
    table = prop.load_table(w)
    other_only = next(r for r in table.rows if prop.basis_of(r) == "presence")
    diff = next(r for r in table.rows if prop.basis_of(r) == "diff")
    d = {r.id: "reject" for r in table.rows}
    d[other_only.id] = {
        "action": "accept",
        "class": "option",
        "name": "has_bank",
        "answers": ALL_Q,
        "wording": {"true": "", "false": ""},
    }
    d[diff.id] = {
        "action": "accept",
        "class": "variable",
        "name": "items.title",
        "answers": ALL_Q,
    }
    prop.record_decisions(w, {"decisions": d}, by="J", now=NOW)
    passed, gaps = prop.gate1(w)
    assert not passed
    reasons = {g["field"]: g["reason"] for g in gaps}
    assert "only in another source" in reasons[other_only.id]
    assert "not an accepted repeated group" in reasons[diff.id]


@pytest.mark.req("AUT-4")
def test_model_proposed_artefact_on_a_difference_needs_the_authors_class(ws):
    """Removing a clause that differs between precedents is the author's call:
    a model-proposed artefact plus a bare accept fails, and Q1 is asked."""
    ip = _row(ws, lambda r: prop.basis_of(r) == "presence" and "INTELL" in r.quote)
    prop.record_proposals(
        ws, {"rows": [{"candidate": ip.candidate_ids[0], "class": "artefact"}]}, now=NOW
    )
    d = full_decisions(ws, {ip.id: "accept"})
    prop.record_decisions(ws, {"decisions": d}, by="Jane Tan", now=NOW)
    passed, gaps = prop.gate1(ws)
    assert not passed
    reasons = [g["reason"] for g in gaps if g["field"] == ip.id]
    assert any("hard rule 2" in r for r in reasons)
    assert any(r.startswith("Q1 not answered") for r in reasons)
    prop.record_decisions(
        ws,
        {
            "decisions": {
                ip.id: {
                    "action": "accept",
                    "class": "artefact",
                    "answers": {"Q1": "negotiated out"},
                }
            }
        },
        by="Jane Tan",
        now=NOW,
    )
    assert prop.gate1(ws) == (True, [])


@pytest.mark.req("AUT-4")
def test_bracketed_form_plan_goes_through_package_i(tmp_path):
    """Package G's form: blanks become variables, the optional clause loses
    its brackets inside a paragraph condition, the drafting note paragraph is
    removed whole, the [one/two] alternatives become a choice (their own
    words, so no added wording); package I tags it and the invariant passes."""
    from coquill_engine.authoring import invariant, tagger
    from coquill_engine.word.text import docx_to_text
    from test_align_support import REPO

    form = REPO / "tests" / "authoring" / "fixtures" / "bracketed_form.docx"
    if not form.is_file():
        pytest.skip("package G's bracketed form is not there yet")
    w = make_ws(tmp_path, [build_real(form, "src1")])
    prop.build_candidates(w)
    d = {}
    for r in prop.load_table(w).rows:
        sig = {e.signal for e in r.evidence}
        if "bracket:blank" in sig:
            d[r.id] = {
                "action": "accept",
                "class": "variable",
                "name": "v_" + r.id.lower(),
                "answers": ALL_Q,
            }
        elif "bracket:optional" in sig:
            d[r.id] = {
                "action": "accept",
                "class": "option",
                "name": "has_insurance",
                "answers": ALL_Q,
                "wording": {"true": "", "false": ""},
            }
        elif "bracket:drafting_note" in sig:
            d[r.id] = {"action": "accept", "class": "artefact"}
        elif "bracket:alternatives" in sig and "one/two" in r.quote:
            d[r.id] = {
                "action": "accept",
                "class": "option",
                "type": "choice",
                "name": "term_years",
                "answers": ALL_Q,
                "wording": {"one": "one", "two": "two"},
            }
        elif prop._bracket_signals(r):
            d[r.id] = {"action": "accept", "class": "one_off", "answers": ALL_Q}
        else:
            d[r.id] = "reject"
    prop.record_decisions(w, {"decisions": d}, by="Jane Tan", now=NOW)
    assert prop.gate1(w) == (True, [])
    plan = loads(TagPlan, (w.dir / "plan.json").read_text(encoding="utf-8"))
    out = w.dir / "template.docx"
    tagger.apply_plan(form, plan, out)
    assert invariant.check(form, out, plan).result == "PASS"
    text = docx_to_text(out)
    assert "{%p if has_insurance %}\nThe Supplier shall maintain" in text
    assert "throughout the term.\n{%p endif %}" in text
    assert "Drafting Note" not in text
    assert "{% if term_years == 'one' %}one{% elif term_years == 'two' %}two" in text


ADDED = {
    "where": {"paragraph": "src1/body/0012", "span": ["4", "14"]},
    "text": "Consultant",
    "class": "variable",
    "name": "consultant_role",
    "answers": ALL_Q,
}


@pytest.mark.req("AUT-4")
def test_author_added_row_reaches_the_plan_and_tags(ws):
    """A row the model never proposed, added by the author at S3: evidence is
    the author's selection, it passes the same Gate 1 and package I tags it."""
    from coquill_engine.authoring import invariant, tagger

    table, lines = prop.record_decisions(
        ws,
        {"decisions": full_decisions(ws), "add": [ADDED]},
        by="Jane Tan",
        now=NOW,
    )
    assert all(ln.status == "accepted" for ln in lines)
    row = prop.added_rows(table)[0]
    assert (row.proposed_by, row.evidence[0].signal, row.evidence[0].text) == (
        "author",
        "author",
        "Consultant",
    )
    assert row.decision.action == "accept" and row.decision.by == "Jane Tan"
    assert prop.miss_rate_line(table).startswith("author-added rows: 1 of ")
    assert prop.gate1(ws) == (True, [])
    plan = loads(TagPlan, (ws.dir / "plan.json").read_text(encoding="utf-8"))
    e = next(e for e in plan.entries if e.row_id == row.id)
    assert (e.paragraph_id, e.span, e.literal, e.tag) == (
        "src1/body/0012",
        [4, 14],
        "Consultant",
        "{{ consultant_role }}",
    )
    out = ws.dir / "template.docx"
    tagger.apply_plan(SPIKE1[0], plan, out)
    assert invariant.check(SPIKE1[0], out, plan).result == "PASS"


@pytest.mark.req("AUT-4")
def test_author_added_rows_are_checked_like_any_other(ws):
    """A span that does not match the extract is refused with its location;
    an added name must still be valid and unique; options need every branch."""
    wrong = {**ADDED, "text": "Client"}
    _, lines = prop.record_decisions(ws, {"add": [wrong]}, by="J", now=NOW)
    assert lines[0].status == "rejected"
    assert (
        "src1/body/0012 [4:14]" in lines[0].reason and "'Consultant'" in lines[0].reason
    )
    outside = {**ADDED, "where": {"paragraph": "src1/body/0012", "span": ["4", "999"]}}
    bad_name = {**ADDED, "name": "<role>_name"}
    _, lines = prop.record_decisions(ws, {"add": [outside, bad_name]}, by="J", now=NOW)
    assert [ln.status for ln in lines] == ["rejected", "rejected"]
    assert not prop.added_rows(prop.load_table(ws))  # nothing half-added
    whole = {
        "where": {"paragraph": "src1/body/0012"},
        "class": "option",
        "name": "has_services_intro",
        "answers": ALL_Q,
        "wording": {"true": ""},
    }
    twin = {
        **ADDED,
        "where": {"paragraph": "src1/body/0015", "span": ["4", "11"]},
        "text": "project",
        "name": "consultant_role",
    }
    prop.record_decisions(
        ws, {"decisions": full_decisions(ws), "add": [whole, twin]}, by="J", now=NOW
    )
    added = prop.added_rows(prop.load_table(ws))
    assert len(added) == 2 and added[0].where.span[0] == 0
    prop.record_decisions(ws, {"add": [ADDED]}, by="J", now=NOW)
    passed, gaps = prop.gate1(ws)
    reasons = " ".join(g["reason"] for g in gaps)
    assert not passed
    assert "every branch: false" in reasons
    assert "name `consultant_role` is used by" in reasons


@pytest.mark.req("AUT-4")
def test_the_model_cannot_add_a_row(ws):
    """Only the author adds rows: the propose body has no add channel."""
    with pytest.raises(GrammarError):
        prop.record_proposals(ws, {"rows": [], "add": [ADDED]}, now=NOW)
    body = {
        "rows": [
            {"where": ADDED["where"], "name": "x", "added_by": "author"},
            {"where": ADDED["where"], "name": "x", "proposed_by": "author"},
        ]
    }
    _, lines = prop.record_proposals(ws, body, now=NOW)
    assert [ln.status for ln in lines] == ["rejected", "rejected"]
    assert not prop.added_rows(prop.load_table(ws))


import re  # noqa: E402  (used by the scaffolding sweep)


def _render_text(docx, context) -> str:
    """The tagged template's text rendered with the engine's environment
    (``{%p``/``{%tr`` read as plain block tags)."""
    import re

    from coquill_engine.expr.environment import make_environment
    from coquill_engine.word.text import docx_to_text

    text = re.sub(r"\{%(p|tr) ", "{% ", docx_to_text(docx))
    return make_environment().from_string(text).render(**context)


def _names(docx) -> set:
    import re

    from jinja2 import meta
    from coquill_engine.expr.environment import make_environment
    from coquill_engine.word.text import docx_to_text

    text = re.sub(r"\{%(p|tr) ", "{% ", docx_to_text(docx))
    return meta.find_undeclared_variables(make_environment().parse(text))


@pytest.mark.req("AUT-4")
def test_no_bracket_scaffolding_survives_any_class(tmp_path):
    """Every bracket shape on package G's form, through every class it can
    take: the tagged template, rendered for each branch, keeps none of the
    form's brackets, footnote marker or "(delete as appropriate)". A reject
    is accepted (see the next test)."""
    from coquill_engine.authoring import invariant, tagger
    from test_align_support import REPO

    form = REPO / "tests" / "authoring" / "fixtures" / "bracketed_form.docx"
    if not form.is_file():
        pytest.skip("package G's bracketed form is not there yet")
    w = make_ws(tmp_path, [build_real(form, "src1")])
    _, table = prop.build_candidates(w)
    bracket_rows = [r for r in table.rows if prop._bracket_signals(r)]
    shapes = {e.signal for r in bracket_rows for e in r.evidence}
    assert {
        "bracket:blank",
        "bracket:default",
        "bracket:alternatives",
        "bracket:optional",
        "bracket:drafting_note",
    } <= shapes

    def base_decisions():
        d = {}
        for r in table.rows:
            if prop._bracket_signals(r):
                d[r.id] = {"action": "accept", "class": "one_off", "answers": ALL_Q}
            else:
                d[r.id] = "reject"
        return d

    other = "No obligation applies."
    classes = {
        "variable": ({"class": "variable", "name": "x_val"}, ["VALUE"]),
        "option": (
            {"class": "option", "name": "x_on", "wording": {"true": "", "false": ""}},
            [True, False],
        ),
        "option2": (
            {
                "class": "option",
                "name": "x_on",
                "wording_origin": "author",
                "wording": {"true": "", "false": other},
            },
            [True, False],
        ),
        "artefact": ({"class": "artefact"}, [None]),
        "one_off": ({"class": "one_off"}, [None]),
    }
    combos = 0
    for row in bracket_rows:
        options = [e for e in row.evidence if e.signal == "bracket:alternatives"]
        todo = dict(classes)
        if options:
            p = prop._para_index(prop.load_models(w)[:1])[row.evidence[0].paragraph_id]
            sig = next(s for s in p.signals if s.span == row.where.span)
            keys = list(sig.detail["options"])
            wording = {k: k for k in keys}
            if sig.detail.get("inline"):  # year[s]: the slot is the suffix
                stem = p.text[: row.where.span[0]].split()[-1]
                wording = {k: k[len(stem) :] for k in keys}
            todo["choice"] = (
                {
                    "class": "option",
                    "type": "choice",
                    "name": "x_pick",
                    "wording": wording,
                },
                keys,
            )
        for label, (decision, values) in todo.items():
            d = base_decisions()
            d[row.id] = {"action": "accept", "answers": ALL_Q, **decision}
            prop.record_decisions(w, {"decisions": d}, by="J", now=NOW)
            passed, gaps = prop.gate1(w)
            if label == "one_off":  # nothing accepted: RA4 refuses (DESIGN §22)
                assert not passed and [g["field"] for g in gaps] == ["(document)"]
                continue
            assert passed, (row.quote, label, gaps)
            plan = loads(TagPlan, (w.dir / "plan.json").read_text(encoding="utf-8"))
            out = tmp_path / f"{row.id}_{label}.docx"
            tagger.apply_plan(form, plan, out)
            assert invariant.check(form, out, plan).result == "PASS", (row.id, label)
            names = _names(out)
            for value in values:
                ctx = {n: "VALUE" for n in names}
                if decision.get("name") in names:
                    ctx[decision["name"]] = value
                lines = _render_text(out, ctx).splitlines()
                body = [ln for ln in lines if "SGHC 999" not in ln]  # citations stay
                rendered = "\n".join(body)
                for bad in ("[", "]", "(delete as appropriate)", "Singapore*"):
                    assert bad not in rendered, (row.quote, label, value, bad)
                # nothing left behind at a removal: no empty brackets, no
                # doubled space, no space before punctuation (the base has none)
                for ln in body:
                    junk = re.search(r"\(\s*\)|\[\s*\]|\S  +\S| [.,;:)]", ln)
                    assert not junk, (row.quote, label, value, ln)
                combos += 1
        # a reject is the author's call: no gap on the row itself (here the
        # document as a whole has nothing accepted, which RA4 refuses)
        d = base_decisions()
        d[row.id] = "reject"
        prop.record_decisions(w, {"decisions": d}, by="J", now=NOW)
        passed, gaps = prop.gate1(w)
        assert [g["field"] for g in gaps] == ["(document)"], gaps
    assert combos >= 80


@pytest.mark.req("AUT-4")
def test_rejected_bracket_row_leaves_the_base_text_byte_identical(tmp_path):
    """A bracket the author rejects is text, not scaffolding: Gate 1 passes,
    the row counts as rejected, and its paragraph is unchanged in the tagged
    template, which passes the invariant check."""
    import zipfile

    from coquill_engine.authoring import invariant, tagger
    from test_align_support import REPO

    form = REPO / "tests" / "authoring" / "fixtures" / "bracketed_form.docx"
    if not form.is_file():
        pytest.skip("package G's bracketed form is not there yet")
    w = make_ws(tmp_path, [build_real(form, "src1")])
    _, table = prop.build_candidates(w)
    singapore = next(
        r
        for r in table.rows
        if r.evidence[0].paragraph_id == "src1/body/0013" and r.quote == "[Singapore]"
    )
    blank = next(r for r in table.rows if r.quote == "[address of Customer]")
    d = {r.id: "reject" for r in table.rows}
    d[blank.id] = {
        "action": "accept",
        "class": "variable",
        "name": "customer_address",
        "answers": ALL_Q,
    }
    prop.record_decisions(w, {"decisions": d}, by="J", now=NOW)
    assert prop.gate1(w) == (True, [])
    assert (
        prop.effective_class(
            prop.load_table(w).rows[[r.id for r in table.rows].index(singapore.id)]
        )
        == "rejected"
    )
    plan = loads(TagPlan, (w.dir / "plan.json").read_text(encoding="utf-8"))
    assert {e.row_id for e in plan.entries} == {blank.id}
    out = tmp_path / "template.docx"
    tagger.apply_plan(form, plan, out)
    assert invariant.check(form, out, plan).result == "PASS"
    tagged = build_real(out, "src1")
    base = build_real(form, "src1")
    by_id = {p.id: p.text for p in tagged.paragraphs}
    para = next(p for p in base.paragraphs if p.id == "src1/body/0013")
    assert by_id[para.id] == para.text and "[Singapore]" in para.text

    def xml(path):
        import re

        doc = zipfile.ZipFile(path).read("word/document.xml").decode("utf-8")
        return re.findall(r"<w:p[ >].*?</w:p>", doc, re.S)

    assert xml(out)[13] == xml(form)[13]  # byte-identical paragraph


@pytest.mark.req("AUT-4", "AUT-11")
def test_a_units_leading_number_is_its_own_row_not_fixed_loop_text(ws):
    """Spike 1's milestones are numbered 3.1, 3.2, 3.3: the number is a row
    the author must decide (an item field), never silently left as fixed text
    of the loop body (every item would print 3.1)."""
    from coquill_engine.authoring import invariant, tagger

    number = _row(
        ws,
        lambda r: r.evidence[0].paragraph_id == "src1/body/0019"
        and r.where.span == [0, 3],
    )
    assert [e.text for e in number.evidence] == ["3.1", "3.2", "3.3"]
    assert number.decision is None and "Q4" in number.questions
    d = full_decisions(ws)
    d.pop(number.id)
    prop.record_decisions(ws, {"decisions": d}, by="J", now=NOW)
    passed, gaps = prop.gate1(ws)
    assert not passed and [g["field"] for g in gaps] == [number.id]
    prop.record_decisions(
        ws,
        {
            "decisions": {
                number.id: {
                    "action": "accept",
                    "class": "variable",
                    "name": "milestones.number",
                    "answers": ALL_Q,
                }
            }
        },
        by="J",
        now=NOW,
    )
    assert prop.gate1(ws) == (True, [])
    plan = loads(TagPlan, (ws.dir / "plan.json").read_text(encoding="utf-8"))
    e = next(e for e in plan.entries if e.row_id == number.id)
    assert (e.paragraph_id, e.span, e.tag) == (
        "src1/body/0019",
        [0, 3],
        "{{ item.number }}",
    )
    out = ws.dir / "template.docx"
    tagger.apply_plan(SPIKE1[0], plan, out)
    assert invariant.check(SPIKE1[0], out, plan).result == "PASS"


#: instruction shapes after the blank "[cheque/bank transfer]" (finding 5)
INSTRUCTION_SHAPES = {
    "round_end": "Payment shall be made by [cheque/bank transfer] (delete as appropriate).",
    "square_end": "Payment shall be made by [cheque/bank transfer] [delete as appropriate].",
    "full_stop_inside": "Payment shall be made by [cheque / bank transfer] (Delete as appropriate.)",
    "capitalised_square_mid": "Pay by [cheque/bank transfer] [Delete as applicable.] within 30 days.",
    "applicable_mid": "Pay by [cheque/bank transfer] (delete as applicable) within 30 days.",
    "starred": "Payment shall be made by [cheque/bank transfer]* (*delete as applicable).",
    "directly_after": "Pay by [cheque/bank transfer](delete as appropriate) within 30 days.",
    "bare_star": "Pay by [cheque/bank transfer] *delete as appropriate",
}
NEIGHBOUR = {
    "variable": ({"class": "variable", "name": "pay_method"}, ["cheque"]),
    "option": (
        {"class": "option", "name": "has_pay", "wording": {"true": "", "false": ""}},
        [True, False],
    ),
    "one_off": ({"class": "one_off"}, [None]),
    "rejected": (None, [None]),
}


@pytest.mark.req("AUT-4")
@pytest.mark.parametrize("shape", sorted(INSTRUCTION_SHAPES))
def test_instruction_extent_sweep(shape, tmp_path):
    """One extent for every drafting instruction: its words, own brackets,
    punctuation inside them, a tying "*" and one adjoining space. Crossed
    with the blank's decision and the instruction's own (artefact or
    rejected): Gate 1 passes, the invariant holds, the rendered text is clean
    and a rejected row's characters are unchanged in the template."""
    from coquill_engine.authoring import invariant, tagger
    from test_align_support import write_docx

    text = INSTRUCTION_SHAPES[shape]
    src = write_docx(tmp_path / "src.docx", ["AGREEMENT", text])
    model = build_real(src, "src1")
    ins = prop.instructions(text)
    assert len(ins) == 1
    core = ins[0]["core"]
    for neighbour, (ndec, values) in NEIGHBOUR.items():
        for own in ("artefact", "rejected"):
            case = (shape, neighbour, own)
            w = make_ws(tmp_path / f"{neighbour}_{own}", [model])
            _, table = prop.build_candidates(w)
            blank = next(r for r in table.rows if r.quote.startswith("[cheque"))
            owner = [
                r
                for r in table.rows
                if r is not blank
                and r.where.span[0] < core[1]
                and core[0] < r.where.span[1]
            ]
            d = {r.id: "reject" for r in table.rows}
            d[blank.id] = (
                "reject"
                if ndec is None
                else {"action": "accept", "answers": ALL_Q, **ndec}
            )
            body = {"decisions": d}
            if owner:
                d[owner[0].id] = (
                    {"action": "accept", "class": "artefact"}
                    if own == "artefact"
                    else "reject"
                )
            elif own == "artefact":  # the author adds the instruction as a row
                body["add"] = [
                    {
                        "where": {"paragraph": "src1/body/0001", "span": list(core)},
                        "text": text[core[0] : core[1]],
                        "class": "artefact",
                    }
                ]
            prop.record_decisions(w, body, by="J", now=NOW)
            passed, gaps = prop.gate1(w)
            accepted = any(
                prop.effective_class(r) in ("variable", "option", "artefact")
                for r in prop.load_table(w).rows
            )
            if not accepted:  # nothing varies: RA4 refuses (DESIGN §22)
                assert not passed and [g["field"] for g in gaps] == ["(document)"]
                assert not (w.dir / "plan.json").exists()
                continue
            assert passed, (case, gaps)
            plan = loads(TagPlan, (w.dir / "plan.json").read_text(encoding="utf-8"))
            out = w.dir / "template.docx"
            tagger.apply_plan(src, plan, out)
            assert invariant.check(src, out, plan).result == "PASS", case
            tagged = build_real(out, "src1").paragraphs[1].text
            final = prop.load_table(w)
            for r in final.rows:
                if prop.effective_class(r) == "rejected":
                    lit = text[r.where.span[0] : r.where.span[1]]
                    assert lit in tagged, (case, r.id, lit, tagged)
            names = _names(out)
            for value in values:
                ctx = {n: "VALUE" for n in names}
                if ndec and ndec.get("name") in names:
                    ctx[ndec["name"]] = value
                line = _render_text(out, ctx).splitlines()[1]
                junk = re.search(r"\(\s*\)|\[\s*\]|\S  +\S| [.,;:)]|\*", line)
                if own == "rejected" or (neighbour == "rejected" and not owner):
                    junk = re.search(r"\(\s*\)|\[\s*\]|\S  +\S| [.,;:)]", line)
                assert not junk, (case, value, line)
                if own == "artefact" and (owner or neighbour != "rejected"):
                    assert "elete as" not in line, (case, value, line)


# --- second review (DESIGN §22): RA1 to RA4, both sides ----------------------

SUPPLY = [
    "SERVICES AGREEMENT",
    "The Supplier shall deliver the goods promptly and with care to the Buyer.",
    "Acme, (Acme) and Acme's duties survive; the Acmeist movement is unrelated.",
]


def _supply_ws(tmp_path, paragraphs=SUPPLY):
    from test_align_support import write_docx

    src = write_docx(tmp_path / "src.docx", paragraphs)
    w = make_ws(tmp_path / "ws", [build_real(src, "src1")])
    prop.build_candidates(w)
    return src, w


def _add(text, para, word, **extra):
    k = text.index(word)
    return {
        "where": {"paragraph": f"src1/body/{para:04d}", "span": [k, k + len(word)]},
        "text": word,
        "answers": ALL_Q,
        **extra,
    }


def _rendered(src, w, ctx):
    from coquill_engine.authoring import tagger

    plan = loads(TagPlan, (w.dir / "plan.json").read_text(encoding="utf-8"))
    out = w.dir / "t.docx"
    tagger.apply_plan(src, plan, out)
    names = _names(out)
    return _render_text(out, {n: ctx.get(n, "VALUE") for n in names}).splitlines()


@pytest.mark.req("AUT-4", "AUT-7")
def test_ra1_inline_option_wording_means_what_it_says(tmp_path):
    src, w = _supply_ws(tmp_path)
    t = SUPPLY[1]
    rows = {r.id: "reject" for r in prop.load_table(w).rows}

    added = []

    def gate(wording):
        dec = {
            "class": "option",
            "name": "allow_delay",
            "wording": wording,
            "wording_origin": "author",
        }
        if not added:
            body = {"decisions": rows, "add": [_add(t, 1, "promptly", **dec)]}
            table, _ = prop.record_decisions(w, body, by="J", now=NOW)
            added.append(prop.added_rows(table)[0].id)
        else:
            body = {
                "decisions": {added[0]: {"action": "accept", "answers": ALL_Q, **dec}}
            }
            prop.record_decisions(w, body, by="J", now=NOW)
        return prop.gate1(w)

    # one side empty: that side prints nothing, with no doubled space
    assert gate({"true": "", "false": "promptly"}) == (True, [])
    yes = _rendered(src, w, {"allow_delay": True})[1]
    no = _rendered(src, w, {"allow_delay": False})[1]
    assert yes == "The Supplier shall deliver the goods and with care to the Buyer."
    assert no == t
    # both empty keeps the default: true prints the base words, false nothing
    assert gate({"true": "", "false": ""}) == (True, [])
    assert _rendered(src, w, {"allow_delay": True})[1] == t
    assert "promptly" not in _rendered(src, w, {"allow_delay": False})[1]
    # two branches printing the same text are refused, naming the row
    passed, gaps = gate({"true": "promptly", "false": "promptly"})
    assert not passed and "print the same text" in gaps[0]["reason"]
    assert gaps[0]["field"].startswith("R")


@pytest.mark.req("AUT-4", "AUT-7")
def test_ra2_occurrences_are_whole_words(tmp_path):
    t = SUPPLY[2]
    assert [t[k : k + 4] for k in prop.find_occurrences("Acme", t)] == ["Acme"] * 3
    assert all(not t[k + 4].isalpha() for k in prop.find_occurrences("Acme", t))
    assert prop.find_occurrences("Acme", "Acmeist and Café-Acme9") == []
    assert prop.find_occurrences("Acme", "Acme’s") == [0]
    src, w = _supply_ws(tmp_path)
    rows = {r.id: "reject" for r in prop.load_table(w).rows}
    add = _add(
        t,
        2,
        "Acme",
        **{
            "class": "variable",
            "name": "client_name",
            "answers": {**ALL_Q, "Q5": "every occurrence"},
        },
    )
    table, _ = prop.record_decisions(
        w, {"decisions": rows, "add": [add]}, by="J", now=NOW
    )
    row = prop.added_rows(table)[0]
    assert len(row.occurrences) == 3  # the count shown is the count wrapped
    assert prop.gate1(w) == (True, [])
    line = _rendered(src, w, {"client_name": "Beta"})[2]
    assert line.startswith("Beta, (Beta) and Beta's duties") and "Acmeist" in line


@pytest.mark.req("AUT-4", "AUT-5")
@pytest.mark.parametrize(
    "answer,ok",
    [
        ("every occurrence", True),
        ("only this one", True),
        ("Only this one.", True),
        ("not all of them, just the parties clause", False),
        ("this one, not all", False),
        ("all except the heading", False),
        ("definition only", False),
    ],
)
def test_ra3_q5_is_a_closed_answer(tmp_path, answer, ok):
    src, w = _supply_ws(tmp_path)
    rows = {r.id: "reject" for r in prop.load_table(w).rows}
    add = _add(
        SUPPLY[2],
        2,
        "Acme",
        **{
            "class": "variable",
            "name": "client_name",
            "answers": {**ALL_Q, "Q5": {"answer": answer, "quote": "as I said"}},
        },
    )
    table, _ = prop.record_decisions(
        w, {"decisions": rows, "add": [add]}, by="J", now=NOW
    )
    assert prop.added_rows(table)[0].decision.answers["Q5.quote"] == "as I said"
    passed, gaps = prop.gate1(w)
    assert passed is ok, gaps
    if not ok:
        assert "`every occurrence` or `only this one`" in gaps[0]["reason"]
        assert not (w.dir / "plan.json").exists()


@pytest.mark.req("AUT-4", "AUT-9")
def test_ra4_nothing_accepted_is_not_a_template(tmp_path):
    src, w = _supply_ws(tmp_path, ["AGREEMENT", "Plain words with no signal."])
    assert prop.load_table(w).rows == []  # no rows at all
    passed, gaps = prop.gate1(w)
    assert not passed and "nothing in the document was accepted as varying" in (
        gaps[0]["reason"]
    )
    (tmp_path / "b").mkdir()
    src, w = _supply_ws(tmp_path / "b", SUPPLY)
    rows = {r.id: "reject" for r in prop.load_table(w).rows}
    if rows:
        prop.record_decisions(w, {"decisions": rows}, by="J", now=NOW)
    add = _add(SUPPLY[2], 2, "Acme", **{"class": "variable", "name": "client_name"})
    table, _ = prop.record_decisions(w, {"add": [add]}, by="J", now=NOW)
    prop.record_decisions(
        w, {"decisions": {prop.added_rows(table)[0].id: "reject"}}, by="J", now=NOW
    )
    passed, gaps = prop.gate1(w)
    assert not passed and [g["field"] for g in gaps] == ["(document)"]
    assert not (w.dir / "plan.json").exists()
    # the twin: one accepted row is enough
    prop.record_decisions(
        w,
        {
            "decisions": {
                prop.added_rows(table)[0].id: {
                    "action": "accept",
                    "class": "variable",
                    "name": "client_name",
                    "answers": ALL_Q,
                }
            }
        },
        by="J",
        now=NOW,
    )
    assert prop.gate1(w) == (True, [])


# --- final read (DESIGN §24, RC4): whole-paragraph option, one side empty ----

ESSENCE = ["AGREEMENT", "Time is of the essence.", "The Buyer shall pay."]


def _render_docx(template, ctx, out):
    from coquill_engine.expr.environment import make_environment
    from coquill_engine.word import adapter

    adapter.render(template, ctx, make_environment(), out)
    return [p.text for p in build_real(out, "src1").paragraphs]


@pytest.mark.req("AUT-4", "AUT-7")
@pytest.mark.parametrize(
    "wording,op_tags,yes,no",
    [
        # one side empty: the block form, the empty side removes the paragraph
        (
            {"true": "", "false": "Time is of the essence."},
            {"{%p if not strict_time %}"},
            None,
            "Time is of the essence.",
        ),
        (
            {"true": "Time is of the essence.", "false": ""},
            {"{%p if strict_time %}"},
            "Time is of the essence.",
            None,
        ),
        (
            {"true": "Time is strictly of the essence.", "false": ""},
            {"{%p if strict_time %}", "Time is strictly of the essence."},
            "Time is strictly of the essence.",
            None,
        ),
        # both empty: the default, also the block form
        (
            {"true": "", "false": ""},
            {"{%p if strict_time %}"},
            "Time is of the essence.",
            None,
        ),
        # both non-empty and different: inline, the paragraph exists either way
        (
            {"true": "Time is of the essence.", "false": "Time is not of the essence."},
            {
                "{% if strict_time %}Time is of the essence.{% else %}"
                "Time is not of the essence.{% endif %}"
            },
            "Time is of the essence.",
            "Time is not of the essence.",
        ),
    ],
    ids=["true-empty", "false-empty", "false-empty-other-words", "both-empty", "both"],
)
def test_rc4_whole_paragraph_option_with_one_empty_side(
    tmp_path, wording, op_tags, yes, no
):
    from coquill_engine.authoring import invariant, tagger
    from test_align_support import write_docx

    src = write_docx(tmp_path / "src.docx", ESSENCE)
    w = make_ws(tmp_path / "ws", [build_real(src, "src1")])
    prop.build_candidates(w)
    add = {
        "where": {"paragraph": "src1/body/0001"},
        "class": "option",
        "name": "strict_time",
        "wording": wording,
        "wording_origin": "author",
        "answers": ALL_Q,
    }
    prop.record_decisions(w, {"add": [add]}, by="J", now=NOW)
    assert prop.gate1(w) == (True, [])
    plan = loads(TagPlan, (w.dir / "plan.json").read_text(encoding="utf-8"))
    assert {e.tag for e in plan.entries} == op_tags
    blocks = [e for e in plan.entries if e.block == "p"]
    assert bool(blocks) == ("{%p" in " ".join(op_tags))
    out = tmp_path / "template.docx"
    tagger.apply_plan(src, plan, out)
    assert invariant.check(src, out, plan).result == "PASS"
    for value, expect in ((True, yes), (False, no)):
        texts = _render_docx(out, {"strict_time": value}, tmp_path / f"{value}.docx")
        assert "" not in texts, texts  # never an empty paragraph left behind
        assert texts[-1] == "The Buyer shall pay."
        if expect is None:
            assert texts == ["AGREEMENT", "The Buyer shall pay."], texts
        else:
            assert texts == ["AGREEMENT", expect, "The Buyer shall pay."], texts


@pytest.mark.req("AUT-4")
def test_rc4_paragraph_block_printed_when_false(ws):
    """A block of several paragraphs worded {true: "", false: <the block>}:
    ``{%p if not name %}`` around it; other words for the false side are
    still refused."""
    bank = _row(ws, lambda r: prop.basis_of(r) == "presence" and "Bank" in r.quote)
    base = {
        "action": "accept",
        "class": "option",
        "name": "has_cash_terms",
        "answers": ALL_Q,
    }
    d = full_decisions(
        ws,
        {
            bank.id: {
                **base,
                "wording": {"true": "", "false": "4.1 Bank Transfer Details"},
            }
        },
    )
    prop.record_decisions(ws, {"decisions": d}, by="J", now=NOW)
    assert prop.gate1(ws) == (True, [])
    plan = loads(TagPlan, (ws.dir / "plan.json").read_text(encoding="utf-8"))
    e = next(e for e in plan.entries if e.row_id == bank.id)
    assert (e.tag, e.paragraph_id, e.end_paragraph_id) == (
        "{%p if not has_cash_terms %}",
        "src1/body/0036",
        "src1/body/0040",
    )
    prop.record_decisions(
        ws,
        {
            "decisions": {
                bank.id: {
                    **base,
                    "wording": {"true": "", "false": "Cash."},
                    "wording_origin": "author",
                }
            }
        },
        by="J",
        now=NOW,
    )
    passed, gaps = prop.gate1(ws)
    assert not passed and "cannot be planned yet" in gaps[0]["reason"]


# --- re-check (DESIGN §25, RD7): sole paragraph keeps the inline form --------


def _cell_doc(tmp_path, cell_paras):
    from test_align_support import para_xml, write_docx_parts

    cell = "".join(para_xml(t) for t in cell_paras)
    body = (
        para_xml("AGREEMENT")
        + '<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/></w:tblPr>'
        + '<w:tblGrid><w:gridCol w:w="9000"/></w:tblGrid>'
        + f'<w:tr><w:tc><w:tcPr><w:tcW w:w="9000" w:type="dxa"/></w:tcPr>{cell}'
        + "</w:tc></w:tr></w:tbl>"
        + para_xml("The Buyer shall pay.")
    )
    return write_docx_parts(tmp_path / "src.docx", body)


@pytest.mark.req("AUT-4", "AUT-7")
@pytest.mark.parametrize(
    "where,cell,block",
    [
        ("cell", ["Time is of the essence."], False),
        ("cell", ["Time is of the essence.", "Notes follow."], True),
        ("header", None, False),
    ],
    ids=["sole-in-cell", "cell-with-sibling", "sole-in-header"],
)
def test_rd7_sole_paragraph_option_stays_inline(tmp_path, where, cell, block):
    """A whole-paragraph option with one empty side: the block form only where
    the paragraph may be removed; the only paragraph of a table cell or a
    header keeps the inline form and stays, empty, on the empty branch."""
    from coquill_engine.authoring import invariant, tagger
    from test_align_support import para_xml, write_docx_parts

    if where == "cell":
        src = _cell_doc(tmp_path, cell)
        pid = "src1/body/0001"
    else:
        src = write_docx_parts(
            tmp_path / "src.docx",
            para_xml("AGREEMENT") + para_xml("The Buyer shall pay."),
            header_xml=para_xml("Time is of the essence."),
        )
        pid = "src1/header1/0000"
    model = build_real(src, "src1")
    assert any(p.id == pid for p in model.paragraphs), [p.id for p in model.paragraphs]
    w = make_ws(tmp_path / "ws", [model])
    prop.build_candidates(w)
    add = {
        "where": {"paragraph": pid},
        "class": "option",
        "name": "strict_time",
        "wording": {"true": "", "false": "Time is of the essence."},
        "wording_origin": "author",
        "answers": ALL_Q,
    }
    prop.record_decisions(w, {"add": [add]}, by="J", now=NOW)
    assert prop.gate1(w) == (True, [])
    plan = loads(TagPlan, (w.dir / "plan.json").read_text(encoding="utf-8"))
    assert any(e.block == "p" for e in plan.entries) is block, plan.entries
    if not block:
        assert [e.tag for e in plan.entries] == [
            "{% if strict_time %}{% else %}Time is of the essence.{% endif %}"
        ]
    out = tmp_path / "template.docx"
    tagger.apply_plan(src, plan, out)
    assert invariant.check(src, out, plan).result == "PASS"
    for value in (True, False):
        rendered = tmp_path / f"{value}.docx"
        texts = {
            p.id: p.text
            for p in [*_render_paragraphs(out, {"strict_time": value}, rendered)]
        }
        target = [t for i, t in texts.items() if i.split("/")[1] == pid.split("/")[1]]
        if value is False:
            assert "Time is of the essence." in target
        elif not block:
            assert "" in target  # the required paragraph stays, empty
        else:
            assert "Time is of the essence." not in target and "" not in target


def _render_paragraphs(template, ctx, out):
    from coquill_engine.expr.environment import make_environment
    from coquill_engine.word import adapter

    adapter.render(template, ctx, make_environment(), out)
    return build_real(out, "src1").paragraphs


@pytest.mark.req("AUT-4")
def test_rd7_removable_knows_the_container(tmp_path):
    """The only paragraph of a cell may not be removed; one of two may; a
    body paragraph may; removing every paragraph of a cell may not."""
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    one = build_real(_cell_doc(tmp_path / "a", ["Only line."]), "src1").paragraphs
    assert not prop.removable(one, ["src1/body/0001"])
    assert prop.removable(one, ["src1/body/0000"])
    two = build_real(_cell_doc(tmp_path / "b", ["A.", "B."]), "src1").paragraphs
    assert prop.removable(two, ["src1/body/0001"])
    assert not prop.removable(two, ["src1/body/0001", "src1/body/0002"])
