"""AUT-6 regression suite: the eight planted defects of spike 2 (report 09
§3.4). Each control is a copy of the spike's redline with one defect; the
invariant check must report that defect, with its location, and only it."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from coquill_engine.authoring import invariant
from coquill_engine.schema._base import from_jsonable
from coquill_engine.schema.authoring import TagPlan

S2 = Path(__file__).resolve().parents[1] / "corpus" / "spike2"
P1 = S2 / "precedents" / "p1_helios_grid_baker_finch_signed_2026-04.docx"
DOC = "word/document.xml"


def plan() -> TagPlan:
    return from_jsonable(
        TagPlan, json.loads((S2 / "plan/tag_plan.v4.json").read_text())
    )


def failed(report) -> set[tuple[str, str | None]]:
    return {(c.name, c.part) for c in report.checks if c.status == "FAIL"}


def where(report, check: str) -> set[tuple[str, object]]:
    return {
        (u["part"], u.get("paragraph")) for u in report.unplanned if u["check"] == check
    }


CONTROLS = [
    # control, failing checks (name, part), (check, part, paragraph) located
    (
        "nc1_untracked_word",
        {("revert_text", DOC), ("canonical_xml", DOC)},
        ("revert_text", DOC, 60),
    ),
    (
        "nc2_untracked_bold",
        {("revert_formatting", DOC), ("canonical_xml", DOC)},
        ("revert_formatting", DOC, 60),
    ),
    (
        "nc3_tracked_other_author",
        {
            ("other_authors_unchanged", DOC),
            ("revert_text", DOC),
            ("canonical_xml", DOC),
        },
        ("revert_text", DOC, 60),
    ),
    (
        "nc4_coquill_unplanned",
        {("inventory_matches_plan", DOC)},
        ("inventory_matches_plan", DOC, 60),
    ),
    ("nc5_merge_runs", {("canonical_xml", DOC)}, ("canonical_xml", DOC, None)),
    (
        "nc6_untracked_footer",
        {("revert_text", "word/footer1.xml"), ("canonical_xml", "word/footer1.xml")},
        ("revert_text", "word/footer1.xml", 0),
    ),
    (
        "nc7_wrong_tag",
        {("inventory_matches_plan", DOC)},
        ("inventory_matches_plan", DOC, 7),
    ),
    (
        "nc8_style_change",
        {("parts_identical", None)},
        ("parts_identical", "word/styles.xml", None),
    ),
]


@pytest.mark.req("AUT-6")
@pytest.mark.parametrize(
    "name, checks, located", CONTROLS, ids=[c[0] for c in CONTROLS]
)
def test_planted_defect_is_caught(name, checks, located):
    report = invariant.check(P1, S2 / "controls" / (name + ".docx"), plan())
    assert report.result == "FAIL"
    assert failed(report) == checks
    check, part, paragraph = located
    assert (part, paragraph) in where(report, check)


@pytest.mark.req("AUT-6")
def test_nc3_names_the_other_author():
    report = invariant.check(P1, S2 / "controls/nc3_tracked_other_author.docx", plan())
    others = [u for u in report.unplanned if u["check"] == "other_authors_unchanged"]
    assert (
        others[0]["author"] == "J. Smith" and "another reviewer" in others[0]["found"]
    )


@pytest.mark.req("AUT-6")
def test_nc4_and_nc7_inventory_detail():
    nc4 = invariant.check(P1, S2 / "controls/nc4_coquill_unplanned.docx", plan())
    (u,) = [x for x in nc4.unplanned if x["check"] == "inventory_matches_plan"]
    assert u["found"][2] == "{{ breach_clause }}" and nc4.missing == []
    nc7 = invariant.check(P1, S2 / "controls/nc7_wrong_tag.docx", plan())
    assert nc7.missing == ["D01"]
    (u,) = [x for x in nc7.unplanned if x["check"] == "inventory_matches_plan"]
    assert u["found"][2] == "{{ purpse }}"


@pytest.mark.req("AUT-6")
@pytest.mark.parametrize(
    "rel", ["redline/template_redline.docx", "template/template.docx"]
)
def test_the_true_redline_and_template_pass_clean(rel):
    report = invariant.check(P1, S2 / rel, plan())
    assert report.result == "PASS"
    assert all(c.status == "PASS" for c in report.checks), [
        c for c in report.checks if c.status != "PASS"
    ]
    assert report.unplanned == [] and report.missing == []
    names = {c.name for c in report.checks}
    assert names == {
        "parts_identical",
        "rels_content_types",
        "inventory_matches_plan",
        "accept_safety",
        "other_authors_unchanged",
        "revert_text",
        "revert_formatting",
        "revert_structure",
        "canonical_xml",
        "scrub_declared",
    }
