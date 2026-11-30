"""ENG-13: each WP-L command's ``--json`` output, produced by the real CLI in
success and failure cases, validates against the schema snapshot in
``tests/unit/protocol/snapshots/response_schema.json`` (every key present,
no extra key, every value of its recorded type, recursively)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from l_helpers import REPO, SPIKE1, answers_body, merlion

SNAP = json.loads(
    (
        REPO / "tests" / "unit" / "protocol" / "snapshots" / "response_schema.json"
    ).read_text()
)
TYPES = SNAP["types"]


def check(value, tp: str, where: str) -> None:
    tp = tp.strip()
    if tp == "any":
        return
    if " | " in tp:
        errors = []
        for alt in tp.split(" | "):
            try:
                check(value, alt, where)
                return
            except AssertionError as exc:
                errors.append(str(exc))
        raise AssertionError(f"{where}: {value!r} matches none of {tp}: {errors}")
    if tp == "null":
        assert value is None, f"{where}: expected null"
        return
    m = re.fullmatch(r"(\w+)\{(.*)\}", tp)
    if m:
        assert value in m.group(2).split(","), f"{where}: {value!r} not in {tp}"
        return
    if tp.startswith("list["):
        assert isinstance(value, list), f"{where}: expected a list"
        for i, v in enumerate(value):
            check(v, tp[5:-1], f"{where}[{i}]")
        return
    if tp.startswith("dict["):
        assert isinstance(value, dict), f"{where}: expected a dict"
        return
    simple = {"str": str, "int": int, "bool": bool, "float": (int, float)}
    if tp in simple:
        assert isinstance(value, simple[tp]) and not (
            tp == "int" and isinstance(value, bool)
        ), f"{where}: {value!r} is not {tp}"
        return
    assert tp in TYPES, f"{where}: unknown type {tp}"
    assert isinstance(value, dict), f"{where}: expected {tp} object"
    assert sorted(value) == sorted(TYPES[tp]), f"{where}: keys of {tp}"
    for key, sub in TYPES[tp].items():
        check(value[key], sub, f"{where}.{key}")


PAYLOAD = {"batch": "BatchSummary", "doctor": "DoctorReport"}


def validate(data: dict, command: str) -> None:
    assert list(data) == SNAP["envelope_keys"]
    assert data["coquill"] == SNAP["envelope"]
    body = {k: v for k, v in data.items() if k not in ("coquill", "engine")}
    check(body, "Response", command)
    assert data["command"] == command
    spec = SNAP["commands"][command]
    if data["state"] != "error" and spec:
        check(data["payload"], PAYLOAD[command], f"{command}.payload")
    elif data["state"] != "error":
        assert data["payload"] is None


@pytest.mark.req("ENG-13")
def test_every_l_command_json_validates_against_the_snapshot(project, tmp_path):
    project.consulting(
        "coquill: 3\nreview: required\nfields:\n"
        "  compensation_amount: {type: money, currency: SGD}\n"
    )
    seen = []

    def run(command, *argv, **kw):
        r = project.json(command, *argv, **kw)
        validate(r.data, command)
        assert r.code == r.data["exit_code"]
        seen.append((command, r.data["state"], r.code))
        return r

    gappy = project.job(
        "consulting_agreement", answers_body(merlion(client_email=None))
    )
    run("finish", gappy)  # exit 3, gaps
    jid = project.job("consulting_agreement", answers_body(merlion()))
    run("finish", jid, "--no-pdf", "--review-copy")  # done
    run("finish", jid)  # error: already done
    run("signoff", jid, stdin="by: A. Reviewer\n!end\n")
    run("signoff", jid, stdin="by: A. Reviewer\n")  # error: truncated
    run(
        "fill",
        "consulting_agreement",
        "--answers",
        str(SPIKE1 / "answers_merlion_robotics.json"),
        "--no-pdf",
    )
    missing = tmp_path / "missing.json"
    missing.write_text(json.dumps(merlion(client_email=None)))
    run("fill", "consulting_agreement", "--answers", str(missing))
    run("fill", "nope", "--answers", str(missing))  # error: not found
    rows = tmp_path / "rows.csv"
    rows.write_text("client_name\nAcme\n")
    run("batch", "consulting_agreement", "--rows", str(rows), "--no-pdf")
    run("doctor")
    run("purge", jid)
    run("purge", jid, "--yes")
    run("purge", "nothing_2026-01-01_01")  # error
    codes = {c: set() for c, _, _ in seen}
    for c, state, code in seen:
        codes[c].add(code)
    assert codes == {
        "finish": {0, 3, 12},
        "signoff": {0, 5},
        "fill": {0, 3, 6},
        "batch": {3},
        "doctor": {0},
        "purge": {0, 6},
    }
