"""Test layer 2: golden outputs for the example packs (PRD section 5.7).

For every answer set in ``examples/<pack>/tests/``, ``fill`` renders the pack in
a fresh project with ``COQUILL_NOW`` fixed, and two things are compared with the
files checked in under ``tests/golden/expected/<pack>/``:

* ``<case>.txt``: the plain-text rendition the engine writes beside the
  document (what graders and reviewers read);
* ``<case>.docx.sha256``: a structural hash of the ``.docx``, over every part
  except ``docProps/`` (the parts that hold the document itself: body, styles,
  numbering, headers, footers, relationships).

``record.*`` is never compared (it carries the job's random ``job_uid``).

The expected files were reviewed by reading each text against its answers file
and the template (see the package M report). To regenerate after a deliberate
change, run with ``COQUILL_UPDATE_GOLDEN=1`` and review the diff before
committing it.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
EXAMPLES = REPO / "examples"
EXPECTED = Path(__file__).resolve().parent / "expected"
SPIKE1 = REPO / "tests" / "corpus" / "spike1"
NOW = "2026-12-01T09:30:00Z"
UPDATE = os.environ.get("COQUILL_UPDATE_GOLDEN") == "1"

PACKS = ["consulting_agreement", "bonterms_mutual_nda"]


def cases() -> list[tuple[str, Path]]:
    found = []
    for pack in PACKS:
        for answers in sorted((EXAMPLES / pack / "tests").glob("*.answers.*")):
            found.append((pack, answers))
    return found


def case_id(item) -> str:
    pack, answers = item
    return f"{pack}/{answers.name.split('.answers.')[0]}"


def cli(project: Path, *argv: str) -> tuple[int, dict]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("COQUILL_")}
    env.update(
        PYTHONPATH=os.pathsep.join([str(REPO / "engine"), str(REPO / "vendor")]),
        COQUILL_NOW=NOW,
    )
    proc = subprocess.run(
        [sys.executable, "-B", "-m", "coquill_engine", *argv, "--json"],
        capture_output=True,
        env=env,
        cwd=project,
        timeout=300,
    )
    err = proc.stderr.decode("utf-8", "replace")
    assert "Traceback" not in err, err
    return proc.returncode, json.loads(proc.stdout.decode("utf-8"))


def project_with(tmp_path: Path, *packs: str) -> Path:
    root = tmp_path / "proj"
    for pack in packs:
        shutil.copytree(EXAMPLES / pack, root / "templates" / pack)
    return root


def structural_hash(docx: Path) -> str:
    h = hashlib.sha256()
    with zipfile.ZipFile(docx) as zf:
        for name in sorted(zf.namelist()):
            if name.startswith("docProps/"):
                continue
            h.update(name.encode("utf-8") + b"\0")
            h.update(zf.read(name))
            h.update(b"\0")
    return h.hexdigest()


def fill(tmp_path: Path, pack: str, answers: Path) -> tuple[str, Path]:
    project = project_with(tmp_path, pack)
    code, data = cli(project, "fill", pack, "--answers", str(answers), "--no-pdf")
    assert code == 0, json.dumps(data, indent=1)
    assert data["gaps"] == []
    by_kind = {o["kind"]: o["path"] for o in data["outputs"]}
    folder = project / "output" / data["job"]

    def locate(rel: str) -> Path:
        p = Path(rel)
        return p if p.is_absolute() else folder / p.name

    return locate(by_kind["txt"]).read_text(encoding="utf-8"), locate(by_kind["docx"])


@pytest.mark.req("PKG-5")
@pytest.mark.parametrize("item", cases(), ids=case_id)
def test_golden_output(tmp_path, item):
    pack, answers = item
    case = answers.name.split(".answers.")[0]
    text, docx = fill(tmp_path, pack, answers)
    digest = structural_hash(docx)
    expected_txt = EXPECTED / pack / f"{case}.txt"
    expected_hash = EXPECTED / pack / f"{case}.docx.sha256"
    if UPDATE:
        expected_txt.parent.mkdir(parents=True, exist_ok=True)
        expected_txt.write_text(text, encoding="utf-8")
        expected_hash.write_text(digest + "\n", encoding="utf-8")
    assert text == expected_txt.read_text(encoding="utf-8")
    assert digest == expected_hash.read_text(encoding="utf-8").strip()
    # The pack's own regression case agrees with the golden text.
    assert text == (answers.parent / f"{case}.expected.txt").read_text("utf-8")


@pytest.mark.req("PKG-5", "ENG-11")
@pytest.mark.parametrize("case", ["merlion_robotics", "northwind_hospitality"])
def test_consulting_agreement_matches_the_v3_render(tmp_path, case):
    """An independent check on the consulting golden files: v3's own render
    of the same answers, through word.text, gives the same text."""
    sys.path[:0] = [str(REPO / "engine"), str(REPO / "vendor")]
    from coquill_engine.word.text import docx_to_text

    expected = (EXPECTED / "consulting_agreement" / f"{case}.txt").read_text("utf-8")
    assert expected == docx_to_text(SPIKE1 / "v3_rendered" / f"{case}.docx")


@pytest.mark.req("PKG-5", "AUT-8")
def test_example_packs_pass_their_own_tests_and_lint(tmp_path):
    project = project_with(tmp_path, *PACKS)
    code, data = cli(project, "test", str(project / "templates"))
    assert code == 0, json.dumps(data, indent=1)
    assert data["checks"] and all(c["status"] == "ok" for c in data["checks"])
    for pack in PACKS:
        code, data = cli(project, "lint", pack)
        assert code == 0, json.dumps(data, indent=1)


@pytest.mark.req("PKG-5")
def test_examples_are_what_the_generator_makes():
    """examples/ is produced by tools/make_examples.py through the engine's
    commands; a hand edit, or an engine change that alters a pack, shows here."""
    proc = subprocess.run(
        [sys.executable, str(REPO / "tools" / "make_examples.py"), "--check"],
        capture_output=True,
        text=True,
        timeout=900,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


@pytest.mark.req("PKG-5")
def test_examples_name_no_real_approver():
    for path in sorted(EXAMPLES.rglob("*")):
        if path.suffix in {".yaml", ".md", ".txt", ".json"}:
            text = path.read_text(encoding="utf-8")
            assert "H. Ang" not in text, path
    for pack in PACKS:
        meta = (EXAMPLES / pack / "coquill.yaml").read_text(encoding="utf-8")
        assert "by: A. Reviewer" in meta
    readme = (EXAMPLES / "bonterms_mutual_nda" / "Readme.md").read_text("utf-8")
    meta = (EXAMPLES / "bonterms_mutual_nda" / "coquill.yaml").read_text("utf-8")
    assert "CC BY 4.0" in readme and "licence: CC BY 4.0" in meta
