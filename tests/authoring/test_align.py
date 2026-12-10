"""WP-H: multi-source alignment (AUT-11) on the spike 1 and spike 2 pairs."""

from __future__ import annotations

import json

import pytest

from coquill_engine.authoring.align import align, merge_ops, share_findings, word_ops
from coquill_engine.authoring import proposal as prop
from coquill_engine.errors import RefusedDocument
from test_align_support import (
    CORPUS,
    SPIKE1,
    SPIKE2,
    build_real,
    make_ws,
    model_from_texts,
)

pytest.importorskip("lxml")


def _idx(pid: str) -> int:
    return int(pid.rsplit("/", 1)[1])


@pytest.fixture(scope="module")
def spike1():
    return [build_real(SPIKE1[0], "src1"), build_real(SPIKE1[1], "src2")]


@pytest.fixture(scope="module")
def spike2():
    return [build_real(SPIKE2[0], "src1"), build_real(SPIKE2[1], "src2")]


@pytest.mark.req("AUT-11")
def test_spike2_varying_spans_match_the_spike_oracle(spike2):
    """Two mutual NDAs: the paragraphs with text differences are exactly the
    spike's D01-D13 and D15 (D14 is a tracked insertion, not form text)."""
    oracle = json.loads(
        (CORPUS / "spike2" / "plan" / "diffs.json").read_text(encoding="utf-8")
    )
    expected = {
        d["loc"]["idx"] for d in oracle["diffs"] if d["kind"] == "text_difference"
    }
    cs = align(spike2)
    got = {_idx(c.paragraph_id) for c in cs.candidates if c.basis == "diff"}
    assert got == expected
    assert {c.basis for c in cs.candidates} == {"diff"}
    assert cs.alignment[0]["share"] > 0.8
    by_text = {c.text for c in cs.candidates}
    # values are whole slots, not word fragments ("14" and "April")
    assert "14 April" in by_text
    assert "Baker & Finch Energy LLP" in by_text
    assert "Helios Grid Pte. Ltd." in by_text  # the abbreviation's dot is kept
    for c in cs.candidates:
        assert not c.single_source
        assert {e.source_id for e in c.evidence} == {"src1", "src2"}
    assert not share_findings(cs)


@pytest.mark.req("AUT-11")
def test_spike1_repeated_group_presence_blocks_and_spans(spike1):
    """Two consulting agreements: milestones are a repeated group (3 vs 1),
    bank details and the IP clause are present in one and absent in the
    other, and rewritten paragraphs are whole-paragraph spans."""
    cs = align(spike1)
    rep = [c for c in cs.candidates if c.basis == "repeat"]
    assert len(rep) == 1
    group = cs.alignment[0]["groups"][0]
    assert group["counts"] == {"src1": 3, "src2": 1}
    assert [_idx(p) for p in group["base_paragraphs"]] == list(range(19, 31))
    pres = [c for c in cs.candidates if c.basis == "presence"]
    blocks = sorted(
        [_idx(e.paragraph_id) for e in c.evidence if e.signal == "present"]
        for c in pres
    )
    assert blocks == [[36, 37, 38, 39, 40], [43, 44]]
    # the milestones are not also reported as present-or-absent blocks
    assert not any(19 <= _idx(c.paragraph_id) <= 30 for c in pres)
    diffs = {_idx(c.paragraph_id): c for c in cs.candidates if c.basis == "diff"}
    assert diffs[13].span == [0, len(spike1[0].paragraphs[13].text)]
    assert diffs[34].text.startswith("40% on signing")  # paired with "Payable in full"
    assert diffs[2].text == "12 January"
    assert diffs[47].text == "Singapore"  # sentence full stop left out
    assert "Singapore International Arbitration Centre" in {
        c.text for c in cs.candidates
    }
    assert 0.5 <= cs.alignment[0]["share"] < 0.9


@pytest.mark.req("AUT-11")
def test_block_absent_from_base_is_anchored_with_the_other_sources_text(spike1):
    """With Northwind as the base, the bank block is in the other source only:
    a zero-width candidate at the insertion point, quoted from the other."""
    cs = align([spike1[1], spike1[0]])
    group = cs.alignment[0]["groups"][0]
    assert group["counts"] == {"src2": 1, "src1": 3}
    pres = [c for c in cs.candidates if c.basis == "presence"]
    assert pres and all(c.span == [0, 0] and c.text == "" for c in pres)
    quoted = [e.text for c in pres for e in c.evidence if e.signal == "present"]
    assert "4.1 Bank Transfer Details" in quoted
    assert "5. INTELLECTUAL PROPERTY" in quoted


@pytest.mark.req("AUT-11")
def test_different_forms_stop_with_src009(spike1, spike2, tmp_path):
    """Hard rule 6: an NDA against a consulting agreement (either way round)
    is probably a different form: SRC009, and propose writes nothing."""
    for pair in ([spike2[0], spike1[0]], [spike1[0], spike2[0]]):
        a, b = pair
        b2 = type(b)(source_id="src2", source_sha256=b.source_sha256)
        b2.paragraphs = [
            type(p)(**{**p.__dict__, "id": "src2/" + p.id.split("/", 1)[1]})
            for p in b.paragraphs
        ]
        cs = align([a, b2])
        found = share_findings(cs, {"src2": "other.docx"})
        assert [f.code for f in found] == ["SRC009"]
        assert "other.docx" in found[0].message
    ws = make_ws(tmp_path, [spike1[0], b2])  # consulting base, NDA other
    with pytest.raises(RefusedDocument) as err:
        prop.build_candidates(ws)
    assert err.value.details["findings"][0]["code"] == "SRC009"
    assert not (ws.dir / "candidates.json").exists()
    assert not (ws.dir / "proposal.json").exists()


@pytest.mark.req("AUT-11")
def test_word_ops_merge_into_slots_and_three_sources_share_evidence():
    a = "Effective Date: 14 April 2026 and so on"
    b = "Effective Date: 2 September 2026 and so on"
    merged = merge_ops(a, b, word_ops(a, b))
    assert [m["a"] for m in merged] == ["14 April"]
    assert [m["b"] for m in merged] == ["2 September"]
    texts = ["Title", "Fee: 100 dollars", "End"]
    m1 = model_from_texts("src1", texts)
    m2 = model_from_texts("src2", ["Title", "Fee: 200 dollars", "End"])
    m3 = model_from_texts("src3", ["Title", "Fee: 300 dollars", "End"])
    cs = align([m1, m2, m3])
    assert len(cs.candidates) == 1
    assert [e.text for e in cs.candidates[0].evidence] == ["100", "200", "300"]
    assert [r["source"] for r in cs.alignment] == ["src2", "src3"]
