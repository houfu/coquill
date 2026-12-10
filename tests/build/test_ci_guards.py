"""Guards on the CI workflow and on test collection (PKG-5).

These keep CI honest: no validation step that can only skip, plugin validation
the moment the v4 plugin manifest exists, and tests/build always collected.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
CI = REPO / ".github" / "workflows" / "ci.yml"
PLUGIN_MANIFEST = REPO / "coquill" / ".claude-plugin" / "plugin.json"


def ci_text() -> str:
    return CI.read_text(encoding="utf-8")


def run_lines() -> list[str]:
    """Every shell line under a `run:` key (comments excluded)."""
    lines, in_run = [], False
    for raw in ci_text().splitlines():
        stripped = raw.strip()
        if stripped.startswith("#"):
            continue
        if stripped.startswith("run:") or stripped.startswith("- run:"):
            in_run = True
            rest = stripped.split("run:", 1)[1].strip()
            if rest not in ("", "|", ">-", ">"):
                lines.append(rest)
            continue
        if in_run and (
            stripped.startswith("- ") or stripped.endswith(":") and ":" in stripped
        ):
            in_run = stripped.startswith("- run:")
        if in_run and stripped:
            lines.append(stripped)
    return lines


@pytest.mark.req("PKG-5", "PKG-1")
def test_plugin_validation_arrives_with_the_plugin_manifest():
    """Fails by design the day Stage 3 adds coquill/.claude-plugin/plugin.json
    unless CI then runs `claude plugin validate --strict coquill`."""
    if not PLUGIN_MANIFEST.exists():
        return
    runs = run_lines()
    assert any(
        "claude plugin validate --strict coquill" in line for line in runs
    ), "coquill/.claude-plugin/plugin.json exists: CI must validate the plugin"
    assert not any("SKIPPED" in line for line in runs)


@pytest.mark.req("PKG-5")
def test_spec_validation_really_runs():
    runs = run_lines()
    assert any(
        "agentskills validate coquill/skills/coquill" in line for line in runs
    ), runs
    assert not any("SKIPPED" in line for line in runs), "a validation step may not skip"
    assert not any("command -v" in line for line in runs)


@pytest.mark.req("PKG-5")
def test_pytest_tests_collects_tests_build_and_not_the_v3_tree():
    """`pytest tests` must collect tests/build (pytest's default skips any
    folder named build) and never the v3 harness."""
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "tests"],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=300,
    )
    files = {
        line.split("::", 1)[0] for line in proc.stdout.splitlines() if "::" in line
    }
    build = [f for f in files if f.startswith("tests/build/")]
    assert len(build) > 0, proc.stdout[-2000:]
    assert not [
        f
        for f in files
        if f.startswith(("tests/harness/", "tests/scenarios/", "tests/fixtures/"))
    ]
