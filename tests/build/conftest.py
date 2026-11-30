"""Fixtures for the build tests: a built skill folder and a clean interpreter.

The skill folder is staged in a temp directory (a copy of coquill/skills/coquill/
without previous build output) and built there, so the tests check the built
skill, not the source tree, and never write into the repository.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools"))

import build_pyz  # noqa: E402

SKILL_SRC = REPO / "coquill" / "skills" / "coquill"
BUILD_OUTPUTS = {"coquill.pyz", "LICENSES"}

EXAMPLE_CANDIDATES = [
    os.environ.get("COQUILL_DEV_EXAMPLE", ""),
    str(REPO / "tests" / "corpus" / "spike1" / "pack"),
    str(
        REPO.parents[2] / "v4-research" / "spike1" / "template" / "consulting_agreement"
    ),
]


def _ignore_build_output(directory: str, names: list[str]) -> set[str]:
    ignored = {n for n in names if n == "__pycache__" or n.endswith(".pyc")}
    if Path(directory).name == "scripts":
        ignored |= BUILD_OUTPUTS & set(names)
    return ignored


@pytest.fixture(scope="session")
def engine_root(tmp_path_factory) -> Path:
    """engine/ if the coquill_engine package exists, else a minimal stand-in."""
    real = REPO / "engine"
    if (real / "coquill_engine" / "__init__.py").is_file():
        return real
    stub = tmp_path_factory.mktemp("engine-stub")
    pkg = stub / "coquill_engine"
    pkg.mkdir()
    (pkg / "__init__.py").write_text('"""Stand-in until engine/ exists."""\n')
    return stub


def build_skill(dest: Path, engine: Path) -> Path:
    """Stage a copy of the skill folder at dest and build it. Returns dest."""
    shutil.copytree(SKILL_SRC, dest, ignore=_ignore_build_output)
    build_pyz.build(engine=engine, vendor=REPO / "vendor", out=dest / "scripts")
    return dest


@pytest.fixture(scope="session")
def built_skill(tmp_path_factory, engine_root) -> Path:
    return build_skill(tmp_path_factory.mktemp("built") / "coquill", engine_root)


@pytest.fixture(scope="session")
def lxml_only(tmp_path_factory) -> Path:
    """A folder whose only importable content is the venv's lxml package."""
    import lxml

    folder = tmp_path_factory.mktemp("lxml-only")
    (folder / "lxml").symlink_to(Path(lxml.__file__).parent, target_is_directory=True)
    return folder


@pytest.fixture(scope="session")
def example_dir() -> Path:
    for candidate in EXAMPLE_CANDIDATES:
        if candidate and (Path(candidate) / "consulting_agreement.docx").is_file():
            return Path(candidate)
    pytest.skip("consulting agreement example not found; set COQUILL_DEV_EXAMPLE")


def _run_clean(code: str, *args: str, cwd: Path | None = None) -> dict:
    """Run code in a fresh interpreter with only the standard library on sys.path.

    -I drops PYTHONPATH, user site and the script directory; -S drops
    site-packages; -B writes no bytecode. The code must print one JSON object
    as its last line of output.
    """
    proc = subprocess.run(
        [sys.executable, "-I", "-S", "-B", "-c", code, *args],
        capture_output=True,
        text=True,
        cwd=cwd,
        timeout=120,
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"child exited {proc.returncode}\nstdout:\n{proc.stdout}\n"
            f"stderr:\n{proc.stderr}"
        )
    return json.loads(proc.stdout.strip().splitlines()[-1])


@pytest.fixture(scope="session")
def run_clean():
    """The _run_clean helper, as a fixture."""
    return _run_clean


@pytest.fixture(scope="session")
def make_skill(engine_root):
    """Build a fresh skill folder at a given path: make_skill(dest) -> dest."""
    return lambda dest: build_skill(dest, engine_root)
