"""AUT-8 (pack tests) and AUT-12 (library workflow): ``test <pack>`` runs a
pack's regression tests and reports per test; a templates folder runs every
pack in it.

The cases use the migrated spike 1 pack. Their expected text is v3's own
render passed through ``word.text`` (independent of the v4 render under
test), which also cross-checks ENG-11.
"""

from __future__ import annotations

import json
import shutil

import pytest

from k_helpers import SPIKE1


def _pack_with_tests(project, name="consulting_agreement"):
    from coquill_engine.word.text import docx_to_text

    pack = project.spike1(name)
    assert project.cli("migrate", name, "--write").code == 0
    tests = pack / "tests"
    tests.mkdir()
    for case in ("merlion_robotics", "northwind_hospitality"):
        shutil.copy(
            SPIKE1 / "pack" / f"answers_{case}.json", tests / f"{case}.answers.json"
        )
        (tests / f"{case}.expected.txt").write_text(
            docx_to_text(SPIKE1 / "v3_rendered" / f"{case}.docx"), encoding="utf-8"
        )
    return pack


@pytest.mark.req("AUT-8", "AUT-12", "ENG-11")
def test_pack_tests_pass_and_report_per_case(project):
    pack = _pack_with_tests(project)
    before = project.snapshot(pack)
    r = project.json("test", "consulting_agreement")
    assert r.code == 0, r.out
    assert [(c["name"], c["status"]) for c in r.data["checks"]] == [
        ("consulting_agreement/merlion_robotics", "ok"),
        ("consulting_agreement/northwind_hospitality", "ok"),
    ]
    assert project.snapshot(pack) == before  # the pack is never written
    assert list((project.root / "output").iterdir()) == []  # nor the project


@pytest.mark.req("AUT-8", "AUT-12")
def test_a_mismatch_fails_with_a_diff(project):
    pack = _pack_with_tests(project)
    exp = pack / "tests" / "northwind_hospitality.expected.txt"
    exp.write_text(exp.read_text().replace("Oregon", "Washington"), encoding="utf-8")
    r = project.json("test", "consulting_agreement")
    assert r.code == 11
    status = {c["name"]: c["status"] for c in r.data["checks"]}
    assert status["consulting_agreement/merlion_robotics"] == "ok"
    assert status["consulting_agreement/northwind_hospitality"] == "fail"
    rows = r.data["payload"]["results"]["consulting_agreement"]
    diff = [x for x in rows if x["name"] == "northwind_hospitality"][0]["diff"]
    assert "-" in diff and "Washington" in diff and "Oregon" in diff
    text = project.cli("test", "consulting_agreement").out
    assert "checks: consulting_agreement/northwind_hospitality fail" in text


@pytest.mark.req("AUT-8")
def test_incomplete_answers_and_missing_expected_fail(project):
    pack = _pack_with_tests(project)
    data = json.loads((SPIKE1 / "pack" / "answers_merlion_robotics.json").read_text())
    del data["client_name"]
    (pack / "tests" / "gap.answers.json").write_text(json.dumps(data))
    (pack / "tests" / "gap.expected.txt").write_text("x")
    (pack / "tests" / "lonely.answers.yaml").write_text("client_name: A\n")
    r = project.json("test", "consulting_agreement")
    assert r.code == 11
    checks = {c["name"]: c for c in r.data["checks"]}
    assert checks["consulting_agreement/gap"]["status"] == "fail"
    assert "client_name" in checks["consulting_agreement/gap"]["detail"]
    assert checks["consulting_agreement/lonely"]["status"] == "fail"
    assert "no expected text" in checks["consulting_agreement/lonely"]["detail"]


@pytest.mark.req("AUT-12")
def test_a_templates_folder_runs_every_pack(project):
    """The library workflow script: `lint templates --all` and `test
    templates` (cli.py has no `--all` for `test`; a folder of packs is run
    whole)."""
    _pack_with_tests(project, "ca_one")
    _pack_with_tests(project, "ca_two")
    bare = project.spike1("no_tests")
    assert project.cli("migrate", "no_tests", "--write").code == 0
    assert bare.is_dir()
    r = project.json("test", "templates")
    assert r.code == 0, r.out
    names = [(c["name"], c["status"]) for c in r.data["checks"]]
    assert names == [
        ("ca_one/merlion_robotics", "ok"),
        ("ca_one/northwind_hospitality", "ok"),
        ("ca_two/merlion_robotics", "ok"),
        ("ca_two/northwind_hospitality", "ok"),
        ("no_tests", "skip"),
    ]
    lint = project.json("lint", "templates", "--all")
    assert lint.code == 0
    assert [c["name"] for c in lint.data["checks"]] == ["ca_one", "ca_two", "no_tests"]


@pytest.mark.req("AUT-8")
def test_run_pack_tests_returns_name_passed_diff(project):
    from coquill_engine.authoring.packtest import run_pack_tests

    pack = _pack_with_tests(project)
    results = [tuple(r) for r in run_pack_tests(pack)]
    assert results == [
        ("merlion_robotics", True, ""),
        ("northwind_hospitality", True, ""),
    ]
