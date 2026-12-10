"""PKG-5: "A pull request that removes an engine file fails CI."

CI runs ``tools/build_pyz.py``, which checks the engine against
``tools/engine_manifest.txt`` before packing. These tests remove (or add) an
engine module in a temporary copy of the tree and show that the build step CI
runs exits non-zero and names the file, and that the manifest matches the tree
as checked in.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TOOLS = REPO / "tools"


def copy_engine(dest: Path) -> Path:
    shutil.copytree(
        REPO / "engine" / "coquill_engine",
        dest / "coquill_engine",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    return dest


def run_build(engine: Path, out: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            str(TOOLS / "build_pyz.py"),
            "--engine",
            str(engine),
            "--out",
            str(out),
        ],
        capture_output=True,
        text=True,
    )


@pytest.mark.req("PKG-5")
def test_manifest_matches_the_engine_tree():
    import build_pyz

    assert build_pyz.read_manifest(build_pyz.DEFAULT_MANIFEST) == (
        build_pyz.engine_files(REPO / "engine")
    ), "run `uv run python tools/build_pyz.py --write-manifest` and review the diff"


@pytest.mark.req("PKG-5")
@pytest.mark.parametrize(
    "victim",
    [
        "coquill_engine/commands/fill.py",  # a leaf no other module imports
        "coquill_engine/job/store.py",
        "coquill_engine/word/adapter.py",
    ],
)
def test_removing_an_engine_file_fails_the_ci_build(tmp_path, victim):
    engine = copy_engine(tmp_path / "engine")
    assert run_build(engine, tmp_path / "ok").returncode == 0  # the copy builds
    (engine / victim).unlink()
    proc = run_build(engine, tmp_path / "out")
    assert proc.returncode != 0
    assert f"missing engine file: {victim}" in proc.stderr
    assert not (tmp_path / "out" / "coquill.pyz").exists()


@pytest.mark.req("PKG-5")
def test_an_unlisted_engine_file_fails_the_build_too(tmp_path):
    engine = copy_engine(tmp_path / "engine")
    (engine / "coquill_engine" / "stray.py").write_text("X = 1\n")
    proc = run_build(engine, tmp_path / "out")
    assert proc.returncode != 0
    assert "engine file not in the manifest: coquill_engine/stray.py" in proc.stderr
