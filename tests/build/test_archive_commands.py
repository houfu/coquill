"""PKG-11 and R18: the built skill runs the engine's commands from its archive.

Every command here is ``python coquill/skills/coquill/scripts/coquill.py …``
from a *staged, built* copy of the skill, in a fresh interpreter whose
``sys.path`` holds the standard library, the venv's lxml and nothing else: no
``engine/``, no ``vendor/``, no site-packages. That is a host with lxml and
nothing installed, which is what PKG-11's "the built skill runs fill on the
bundled example" asks for.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SPIKE1 = REPO / "tests" / "corpus" / "spike1" / "pack"
BRACKETED = REPO / "tests" / "authoring" / "fixtures" / "bracketed_form.docx"
NOW = "2026-12-01T09:30:00Z"
CA_OVERLAY = (
    "coquill: 3\nfields:\n  compensation_amount: {type: money, currency: SGD}\n"
)
WATCHED = ["coquill_engine", "docx", "docxtpl", "jinja2", "yaml", "lxml"]

# Runs the entry script as a host would, then reports where modules came from.
RUNNER = r"""
import json, runpy, sys
script, lxml_dir = sys.argv[1], sys.argv[2]
sys.path.insert(0, lxml_dir)
sys.argv = [script] + sys.argv[3:]
code = 0
try:
    runpy.run_path(script, run_name="__main__")
except SystemExit as exc:
    code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
sys.stdout.flush()
origins = {}
for name in %r:
    mod = sys.modules.get(name)
    origins[name] = getattr(mod, "__file__", None) if mod else None
sys.stderr.write("\nCOQUILL_ORIGINS " + json.dumps(origins) + "\n")
sys.exit(code)
""" % (WATCHED,)


@dataclass
class Run:
    code: int
    out: str
    err: str
    origins: dict

    @property
    def data(self) -> dict:
        return json.loads(self.out)


@pytest.fixture(scope="module")
def skill_run(built_skill, lxml_only, tmp_path_factory):
    cache = tmp_path_factory.mktemp("unpack-cache")
    entry = built_skill / "scripts" / "coquill.py"

    def run(*args: str, project: Path, stdin: str = "") -> Run:
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("PYTHON", "COQUILL_", "VIRTUAL_ENV"))
        }
        env.update(COQUILL_NOW=NOW, COQUILL_CACHE_DIR=str(cache))
        proc = subprocess.run(
            [sys.executable, "-I", "-S", "-B", "-c", RUNNER, str(entry), str(lxml_only)]
            + list(args)
            + ["--project", str(project), "--json"],
            input=stdin.encode("utf-8"),
            capture_output=True,
            env=env,
            cwd=project,
            timeout=300,
        )
        err = proc.stderr.decode("utf-8", "replace")
        marker = err.rsplit("COQUILL_ORIGINS ", 1)
        assert len(marker) == 2, err
        return Run(
            proc.returncode,
            proc.stdout.decode("utf-8"),
            marker[0],
            json.loads(marker[1]),
        )

    run.archive = str((built_skill / "scripts" / "coquill.pyz").resolve())
    return run


def assert_from_archive(run: Run, archive: str, *names: str) -> None:
    for name in ("coquill_engine",) + names:
        origin = run.origins[name]
        assert origin is not None, f"{name} was not imported"
        if name == "docx":
            assert "coquill-" in origin, origin  # unpacked from the archive (R18)
        else:
            assert os.path.realpath(origin).startswith(archive + "/"), (name, origin)
    repo = str(REPO)
    for name, origin in run.origins.items():
        if origin and name != "lxml":
            assert not os.path.realpath(origin).startswith(repo + "/"), (name, origin)


def project_with_pack(root: Path) -> Path:
    pack = root / "templates" / "consulting_agreement"
    pack.mkdir(parents=True)
    shutil.copy(SPIKE1 / "consulting_agreement.docx", pack)
    (pack / "coquill.yaml").write_text(CA_OVERLAY, encoding="utf-8")
    return root


def docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as zf:
        return re.sub(r"<[^>]+>", "", zf.read("word/document.xml").decode("utf-8"))


# --- generation ---------------------------------------------------------------


@pytest.mark.req("PKG-11", "R18")
def test_built_skill_runs_fill_on_the_example(skill_run, tmp_path):
    project = project_with_pack(tmp_path / "proj")
    r = skill_run(
        "fill",
        "consulting_agreement",
        "--answers",
        str(SPIKE1 / "answers_merlion_robotics.json"),
        "--no-pdf",
        project=project,
    )
    assert r.code == 0, r.out + r.err
    assert r.data["state"] == "done" and r.data["gaps"] == []
    assert_from_archive(r, skill_run.archive, "docx", "docxtpl", "jinja2", "yaml")
    job = r.data["job"]
    folder = project / "output" / job
    text = docx_text(folder / f"{job}.docx")
    assert "Merlion Robotics Pte. Ltd." in text and "Priya Raman" in text
    assert "{{" not in text and "{%" not in text
    plain = (folder / f"{job}.txt").read_text(encoding="utf-8")
    assert "SGD 48,000.00" in plain and "Site survey" in plain


@pytest.mark.req("PKG-11")
def test_built_skill_runs_doctor_and_lint(skill_run, tmp_path):
    project = project_with_pack(tmp_path / "proj")
    doctor = skill_run("doctor", project=project)
    assert doctor.code in (0, 10), doctor.out + doctor.err
    assert doctor.data["state"] == "info"
    lint = skill_run("lint", "consulting_agreement", project=project)
    assert lint.code == 0, lint.out + lint.err
    assert_from_archive(lint, skill_run.archive)


def interview_body(answers: dict, turn: int) -> str:
    """The Merlion answers as one ``set`` body, as the interviewer would send
    them: gates and choices carry the user's words (GEN-15)."""
    lines = [f"!turn {turn}", "!from user"]
    for name, value in answers.items():
        if isinstance(value, list):
            for item in value:
                first = True
                for key, text in item.items():
                    index = "+" if first else "-1"
                    lines.append(f"{name}[{index}].{key}: {text}")
                    first = False
        elif isinstance(value, bool):
            word = "yes" if value else "no"
            lines.append(f"!quote {name}: {word}, please include it")
            lines.append(f"{name}: {word}")
        else:
            lines.append(f"{name}: {value}")
    lines.append("!end")
    return "\n".join(lines) + "\n"


@pytest.mark.req("PKG-11", "R18")
def test_built_skill_runs_an_interview_start_set_finish(skill_run, tmp_path):
    project = project_with_pack(tmp_path / "proj")
    start = skill_run("start", "consulting_agreement", project=project)
    assert start.code == 0, start.out + start.err
    job = start.data["job"]
    answers = json.loads((SPIKE1 / "answers_merlion_robotics.json").read_text("utf-8"))
    answers["compensation_amount"] = "SGD 48,000"
    answers["governing_law"] = "Singapore"
    setr = skill_run("set", job, project=project, stdin=interview_body(answers, 2))
    assert setr.code in (0, 4), setr.out + setr.err
    finish = skill_run("finish", job, "--no-pdf", project=project)
    if finish.code == 3:  # a gap names what the body did not settle
        pytest.fail(f"finish found gaps after set: {finish.out}\nset said: {setr.out}")
    assert finish.code == 0, finish.out + finish.err
    assert_from_archive(finish, skill_run.archive, "docx", "docxtpl", "jinja2")
    text = docx_text(project / "output" / job / f"{job}.docx")
    assert "Merlion Robotics Pte. Ltd." in text and "{{" not in text


# --- authoring ----------------------------------------------------------------

PROVENANCE = """turn: 1
confirmed_by: Pat Example
sources:
  bracketed_form.docx:
    origin: "fictitious test form"
    licence: null
    share_scope: firm
    reuse: {basis: firm_form, quote: "our own form, fine to reuse"}
!end
"""


@pytest.mark.req("PKG-11", "R18")
def test_built_skill_runs_author_intake_and_extract(skill_run, tmp_path):
    project = tmp_path / "proj"
    (project / "templates").mkdir(parents=True)
    source = tmp_path / "bracketed_form.docx"
    shutil.copy(BRACKETED, source)
    body = tmp_path / "provenance.yaml"
    body.write_text(PROVENANCE, encoding="utf-8")
    intake = skill_run(
        "author",
        "intake",
        "services",
        "--source",
        str(source),
        "--base",
        str(source),
        "--in",
        str(body),
        project=project,
    )
    assert intake.code == 0, intake.out + intake.err
    extract = skill_run("author", "extract", "author/services", project=project)
    assert extract.code == 0, extract.out + extract.err
    assert_from_archive(extract, skill_run.archive)
    assert extract.origins["lxml"] is not None  # the host's lxml did the reading
    model = project / "authoring" / "services" / "extract" / "src1.json"
    data = json.loads(model.read_text("utf-8"))
    texts = json.dumps(data, ensure_ascii=False)
    assert "SERVICES AGREEMENT" in texts and "insert name of Supplier" in texts
