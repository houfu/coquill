"""ENG-1 on real Word files, through ``word.reader_for()`` (WP-C1's reader):
the six Word probes of report 01 §3.2, the spike 1 consulting agreement and
the Bonterms NDA."""

from __future__ import annotations

from pathlib import Path

import pytest

from coquill_engine.template.compiler import compile_source

CORPUS = Path(__file__).resolve().parents[2] / "corpus"
DP = CORPUS / "probes" / "dprobes"


def read(path: Path):
    from coquill_engine import word
    from coquill_engine.errors import DependencyMissing

    try:
        return word.reader_for()(path)
    except DependencyMissing:  # pragma: no cover - lxml absent
        pytest.skip("Word reader not available")


def summary(c) -> dict[str, str]:
    out = {}
    for n, s in c.fields.items():
        v = s.type.value
        if s.choices:
            v += "[" + ",".join(ch.key for ch in s.choices) + "]"
        if s.when:
            v += " when " + s.when.src
        out[n] = v
        for a, i in s.item_fields.items():
            out[f"{n}.{a}"] = i.type.value + (f" when {i.when.src}" if i.when else "")
    return out


# probe -> (fields, TPL codes, (kind, block) of control nodes)
WORD_PROBES = {
    "d1_split_runs": (
        {
            "party_name": "text",
            "counterparty_name": "text",
            "include_warranty": "boolean",
            "warranty_terms": "text when include_warranty",
        },
        ["TPL021", "TPL021"],
        [("if", "inline")],
    ),
    "d2_p_tags": (
        {
            "jurisdiction_type": "choice[siac,other]",
            "seat_city": "text when jurisdiction_type == 'siac'",
            "parties_list": "list",
            "parties_list.name": "text",
            "parties_list.place_of_incorporation": "text",
            "signatory_name": "text",
        },
        [],
        [("if", "p"), ("for", "p")],
    ),
    "d3_tr_tags": (
        {
            "line_items": "list",
            "line_items.description": "text",
            "line_items.amount": "text",
            "total_amount": "money",
        },
        [],
        [("for", "tr")],
    ),
    "d4_smart_quotes": (
        {
            "jurisdiction_type": "choice[siac,other]",
            "seat_city": "text when jurisdiction_type == 'siac'",
        },
        ["TPL021", "TPL021"],
        [("if", "inline")],
    ),
    "d5_header_footer": (
        {"client_name": "text", "matter_ref": "text", "firm_name": "text"},
        [],
        [],
    ),
    "d6_nested_table": ({"nested_cell_var": "text", "body_var": "text"}, [], []),
}


@pytest.mark.req("ENG-1", "D7", "D8")
@pytest.mark.parametrize("name", sorted(WORD_PROBES))
def test_word_probe(name):
    fields, codes, tree = WORD_PROBES[name]
    c = compile_source(
        read(DP / name / f"{name}.docx"), None, pack_name=name, overlay_sha256=None
    )
    assert summary(c) == fields
    assert sorted(f.code for f in c.findings if f.code.startswith("TPL")) == codes
    assert [(n.kind, n.block) for n in c.tree if n.kind != "out"] == tree
    # errors of every family: d3's loop is read, but the pack is refused by
    # C2's DOC008 ({%tr %} wraps every row: the table could end up rowless)
    errors = sorted(f.code for f in c.findings if f.severity.value == "error")
    assert errors == (["DOC008"] if name == "d3_tr_tags" else [])


@pytest.mark.req("ENG-1")
def test_spike1_consulting_agreement():
    c = compile_source(
        read(CORPUS / "spike1" / "pack" / "consulting_agreement.docx"),
        None,
        pack_name="consulting_agreement",
        overlay_sha256=None,
    )
    assert not [f for f in c.findings if f.severity.value == "error"]
    s = summary(c)
    assert s["milestones"] == "list"
    assert s["milestones.due_date"] == "date"
    assert s["include_bank_details"] == "boolean"
    for f in (
        "bank_name",
        "bank_account_name",
        "bank_account_number",
        "bank_swift_code",
    ):
        assert s[f] == "text when include_bank_details"
    assert s["compensation_amount"] == "money"
    assert s["agreement_date"] == "date"
    assert len(c.fields) == 21


@pytest.mark.req("ENG-1", "D9")
def test_bonterms_nda():
    c = compile_source(
        read(CORPUS / "v3_packs" / "Bonterms_Mutual_NDA" / "Bonterms-Mutual-NDA.docx"),
        None,
        pack_name="Bonterms_Mutual_NDA",
        overlay_sha256=None,
    )
    assert not [f for f in c.findings if f.severity.value == "error"]
    assert len(c.fields) == 13  # v3 found the same 13 variables
    assert c.fields["effective_date"].type.value == "date"
    assert [f.code for f in c.findings if f.code == "NAM001"]  # party1_*, by position


@pytest.mark.req("ENG-1", "ENG-2", "ENG-8")
def test_compile_pack_end_to_end_with_real_overlay(tmp_path, monkeypatch):
    import shutil

    from coquill_engine.template.compiler import compile_pack
    from coquill_engine.template.pack import load_pack

    read(DP / "d2_p_tags" / "d2_p_tags.docx")  # skips when no reader
    monkeypatch.setenv("COQUILL_NOW", "2026-12-01T00:00:00Z")
    d = tmp_path / "templates" / "d2"
    d.mkdir(parents=True)
    shutil.copy(DP / "d2_p_tags" / "d2_p_tags.docx", d)
    (d / "coquill.yaml").write_text(
        'coquill: "3"\nmeta:\n  display_name: D2\nfields:\n'
        "  jurisdiction_type:\n    label: Seat\n    choices:\n"
        "      siac: {label: SIAC}\n      icc: {label: ICC}\n",
        encoding="utf-8",
    )
    c = compile_pack(load_pack("d2", [tmp_path / "templates"]))
    jt = c.fields["jurisdiction_type"]
    assert [(ch.key, ch.label, ch.derived) for ch in jt.choices] == [
        ("siac", "SIAC", True),
        ("icc", "ICC", False),
    ]
    assert jt.ask == "What is the seat?"
    assert c.overlay.display_name == "D2"
    assert c.compiled_at == "2026-12-01T00:00:00Z"
    assert [f.data["value"] for f in c.findings if f.code == "TPL014"] == ["icc"]
    assert (d / ".coquill" / "compiled.json").is_file()
