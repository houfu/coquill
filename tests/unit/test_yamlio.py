"""DESIGN §21 "Duplicate keys": ``yamlio.load`` refuses a mapping that gives
one key twice, at any depth; in ``coquill.yaml`` that is lint error OVL015.
§21 "Pending values": ``may_stay_pending`` still loads and warns OVL014."""

from __future__ import annotations

from pathlib import Path

import pytest

from coquill_engine import yamlio
from coquill_engine.errors import DuplicateKey, ExitCode, InputRefused
from coquill_engine.schema.common import Severity
from coquill_engine.template.overlay import load_overlay

CASES = {
    "top_level": ("rules:\n  - id: a\nrules:\n  - id: b\n", "rules", 3, 1),
    "nested": ("fields:\n  fee:\n    label: Fee\n    label: Price\n", "label", 4, 3),
    "list_item": ("rules:\n  - id: a\n    check: x > 1\n    id: b\n", "id", 4, 2),
}


@pytest.mark.req("ENG-7", "ENG-19")
@pytest.mark.parametrize("case", sorted(CASES))
def test_duplicate_key_refused_with_key_and_line(case):
    text, key, line, first = CASES[case]
    with pytest.raises(DuplicateKey) as info:
        yamlio.load(text)
    err = info.value
    assert isinstance(err, InputRefused) and err.exit_code is ExitCode.INPUT_REFUSED
    assert (err.key, err.line, err.first_line) == (key, line, first)
    assert f"`{key}`" in err.message and f"line {line}" in err.message


@pytest.mark.req("ENG-7")
def test_same_content_merged_loads():
    data = yamlio.load("rules:\n  - id: a\n  - id: b\nfields:\n  fee: {label: Fee}\n")
    assert [r["id"] for r in data["rules"]] == ["a", "b"]
    assert yamlio.load("a: 1\nb: {a: 2}\nc: [{a: 3}, {a: 4}]\n")["c"][1]["a"] == "4"


@pytest.mark.req("ENG-7")
def test_answers_text_with_repeated_key_refused_whole():
    with pytest.raises(DuplicateKey):
        yamlio.load("client: Acme Pte Ltd\nfee: 500\nclient: Beta Ltd\n")


def _overlay(tmp_path: Path, text: str):
    p = tmp_path / "coquill.yaml"
    p.write_text(text, encoding="utf-8")
    return load_overlay(p)


@pytest.mark.req("ENG-7")
def test_overlay_duplicate_key_is_ovl015(tmp_path):
    _ov, findings = _overlay(
        tmp_path,
        "coquill: 3\nrules:\n  - id: a\n    check: x > 1\n    message: m\n"
        "rules:\n  - id: b\n    check: y > 1\n    message: n\n",
    )
    codes = [f for f in findings if f.code == "OVL015"]
    assert codes and codes[0].severity is Severity.ERROR
    assert codes[0].data == {"key": "rules", "line": 6}
    assert codes[0].location is not None and codes[0].location.line == 6


@pytest.mark.req("ENG-7")
def test_may_stay_pending_loads_and_warns_ovl014(tmp_path):
    ov, findings = _overlay(
        tmp_path, "coquill: 3\nfields:\n  notes: {may_stay_pending: true}\n"
    )
    assert ov.fields["notes"].may_stay_pending is True
    w = [f for f in findings if f.code == "OVL014"]
    assert w and w[0].severity is Severity.WARNING
    assert w[0].data["key"] == "may_stay_pending" and "notes" in w[0].data["name"]
    _ov, none = _overlay(
        tmp_path, "coquill: 3\nfields:\n  notes: {may_stay_pending: false}\n"
    )
    assert not [f for f in none if f.code == "OVL014"]


# --- DESIGN §23: the same judgement for JSON ------------------------------------


@pytest.mark.req("ENG-19", "GEN-8")
@pytest.mark.parametrize(
    "text, key",
    [
        ('{"client": "Acme Pte Ltd", "fee": "100", "client": "Beta LLP"}', "client"),
        ('{"items": [{"a": 1, "a": 2}]}', "a"),
        ('{"outer": {"x": 1, "y": {"z": 1, "z": 2}}}', "z"),
    ],
    ids=["top_level", "in_list_item", "nested"],
)
def test_json_duplicate_key_refused(text, key):
    with pytest.raises(DuplicateKey) as info:
        yamlio.load_json(text, where="answers.json")
    err = info.value
    assert err.exit_code is ExitCode.INPUT_REFUSED and err.key == key
    assert err.line is None and err.message.startswith("answers.json: ")


@pytest.mark.req("ENG-19", "GEN-8")
def test_json_without_duplicates_loads():
    from decimal import Decimal

    data = yamlio.load_json(
        '{"client": "Acme", "fee": 100.5, "items": [{"a": 1}, {"a": 2}]}',
        parse_float=Decimal,
    )
    assert data["fee"] == Decimal("100.5") and data["items"][1]["a"] == 2


@pytest.mark.req("ENG-19")
def test_yaml_duplicate_names_the_file():
    with pytest.raises(DuplicateKey) as info:
        yamlio.load("a: 1\na: 2\n", where="answers.yaml")
    assert info.value.message.startswith("answers.yaml: `a` is given twice (line 2")
    assert info.value.details["where"] == "answers.yaml"
