"""AUT-6 invariant check beyond the planted controls: invented text outside
the plan (kill criterion 5 of §5.4a), wording slipped in beside a tag,
tracked changes of every kind by other authors, declared scrub, and the
plan read against G's paragraph ids."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from coquill_engine.authoring import invariant, tagger
from coquill_engine.schema._base import from_jsonable
from coquill_engine.schema.authoring import TagPlan
from coquill_engine.word import ox

S2 = Path(__file__).resolve().parents[1] / "corpus" / "spike2"
P1 = S2 / "precedents" / "p1_helios_grid_baker_finch_signed_2026-04.docx"
DOC = "word/document.xml"


@pytest.fixture(autouse=True)
def _now(monkeypatch):
    monkeypatch.setenv("COQUILL_NOW", "2026-12-01T09:00:00Z")


def plan() -> TagPlan:
    return from_jsonable(
        TagPlan, json.loads((S2 / "plan/tag_plan.v4.json").read_text())
    )


def tagged(tmp_path: Path, p: TagPlan | None = None) -> tuple[Path, Path]:
    base = tmp_path / "base.docx"
    shutil.copy(P1, base)
    out = tmp_path / "template.docx"
    tagger.apply_plan(base, p or plan(), out)
    return base, out


def mutate(src: Path, dst: Path, fn) -> Path:
    pkg = ox.open_package(src)
    root = pkg.xml(DOC)
    fn(root)
    pkg.set_xml(DOC, root)
    pkg.save(dst)
    return dst


def first_t(p):
    return next(p.iter(ox.q("w:t")))


def failed(report):
    return {c.name for c in report.checks if c.status == "FAIL"}


@pytest.mark.req("AUT-6")
def test_invented_text_outside_the_plan_is_caught(tmp_path):
    base, tpl = tagged(tmp_path)

    def invent(root):
        t = first_t(tagger.paragraphs(root)[58])
        t.text = t.text + " The Recipient shall indemnify the Discloser."

    bad = mutate(tpl, tmp_path / "bad.docx", invent)
    report = invariant.check(base, bad, plan())
    assert report.result == "FAIL"
    assert "revert_text" in failed(report)
    (u,) = [x for x in report.unplanned if x["check"] == "revert_text"]
    assert u["paragraph"] == 58 and "indemnify" in u["found"]


@pytest.mark.req("AUT-6")
def test_wording_slipped_in_beside_a_tag_is_caught(tmp_path):
    base, tpl = tagged(tmp_path)

    def slip(root):
        p = tagger.paragraphs(root)[7]
        t = [x for x in p.iter(ox.q("w:t")) if "{{ purpose }}" in (x.text or "")][0]
        t.text = t.text + " (non-exclusive)"

    bad = mutate(tpl, tmp_path / "bad.docx", slip)
    report = invariant.check(base, bad, plan())
    assert "inventory_matches_plan" in failed(report)
    assert report.missing == ["D01"]
    (u,) = [x for x in report.unplanned if x["check"] == "inventory_matches_plan"]
    assert u["paragraph"] == 7 and u["found"] == "{{ purpose }} (non-exclusive)"


@pytest.mark.req("AUT-6")
def test_tag_formatting_changed_is_caught(tmp_path):
    base, tpl = tagged(tmp_path)

    def bold(root):
        p = tagger.paragraphs(root)[9]
        r = next(p.iter(ox.q("w:r")))
        rpr = r.find(ox.q("w:rPr"))
        if rpr is None:
            rpr = ox.element("w:rPr")
            r.insert(0, rpr)
        rpr.append(ox.element("w:caps"))

    report = invariant.check(base, mutate(tpl, tmp_path / "bad.docx", bold), plan())
    assert failed(report) == {"revert_formatting"}


@pytest.mark.req("AUT-6")
def test_missing_paragraph_is_located(tmp_path):
    base, tpl = tagged(tmp_path)

    def drop(root):
        p = tagger.paragraphs(root)[60]
        p.getparent().remove(p)

    report = invariant.check(base, mutate(tpl, tmp_path / "bad.docx", drop), plan())
    assert "inventory_matches_plan" in failed(report)
    assert any(u.get("kind") == "paragraphs delete" for u in report.unplanned)


@pytest.mark.req("AUT-6")
@pytest.mark.parametrize("kind", tagger.TRACKED_KINDS)
def test_other_authors_changes_of_every_kind(tmp_path, kind):
    base, tpl = tagged(tmp_path)

    def plant(root):
        p = tagger.paragraphs(root)[61]
        p.append(ox.element("w:" + kind, {"w:id": "88001", "w:author": "J. Smith"}))

    report = invariant.check(base, mutate(tpl, tmp_path / "bad.docx", plant), plan())
    assert "other_authors_unchanged" in failed(report)
    (u,) = [x for x in report.unplanned if x["check"] == "other_authors_unchanged"]
    assert (u["kind"], u["author"]) == (kind, "J. Smith")


@pytest.mark.req("AUT-6", "ENG-18")
def test_scrub_must_be_declared(tmp_path):
    from coquill_engine.word.scrub import DEFAULT_SCRUB, scrub

    base, tpl = tagged(tmp_path)
    scrubbed = tmp_path / "scrubbed.docx"
    keep = [
        i for i in DEFAULT_SCRUB if i not in ("core:creator", "core:lastModifiedBy")
    ]
    scrub(tpl, scrubbed, keep=keep)
    undeclared = invariant.check(base, scrubbed, plan())
    assert {"parts_identical", "scrub_declared"} <= failed(undeclared)
    p = plan()
    p.scrub = ["core:creator", "core:lastModifiedBy"]
    declared = invariant.check(base, scrubbed, p)
    assert declared.result == "PASS", [c for c in declared.checks if c.status != "PASS"]
    assert not list(tmp_path.glob(".*scrubref*"))


@pytest.mark.req("AUT-6")
def test_plan_paragraph_ids_match_g_extract():
    """The converted spike plan's ids, read against package G's extract."""
    extract = pytest.importorskip("coquill_engine.authoring.extract")
    if not hasattr(extract, "build_model"):
        pytest.skip("authoring.extract.build_model has not landed")
    digest = hashlib.sha256(P1.read_bytes()).hexdigest()
    model = extract.build_model(P1, "src1", digest)
    by_id = {p.id: p for p in model.paragraphs}
    for e in plan().entries:
        para = by_id[e.paragraph_id]
        assert para.text == e.expected_paragraph_text
        assert para.text[e.span[0] : e.span[1]] == e.literal
