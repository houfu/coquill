"""Pack regression tests (``test <pack>``; AUT-8 tests, AUT-12). Owner: WP-K.

For each ``tests/*.answers.yaml`` run fill in a temp dir and compare the text
rendition with ``*.expected.txt`` exactly.

As built:

* A case is ``tests/<case>.answers.yaml`` (or ``.answers.json``) with
  ``tests/<case>.expected.txt`` beside it; an answers file without its
  expected text is a failed case ("no expected text"), never skipped.
* Each case runs ``fill`` (``commands.fill.fill_job``, the code the ``fill``
  command runs: unattended, strict, no PDF) in a throwaway project holding a
  copy of the pack, so the pack and the user's project are never written.
* The comparison is exact on the ``.txt`` rendition (``word.text``); the diff
  is a unified diff, cut to 40 lines. An incomplete fill fails with its gaps.
* :func:`run_library_tests` runs every pack folder under a templates folder
  (sorted; packs without ``tests/`` are reported with no cases).
"""

from __future__ import annotations

import difflib
import shutil
import tempfile
from pathlib import Path
from typing import NamedTuple

MAX_DIFF_LINES = 40


class CaseResult(NamedTuple):
    """(name, passed, diff), as the stub promised; indexable and named."""

    name: str
    passed: bool
    diff: str = ""


def cases(pack_dir: Path) -> list[tuple[str, Path, Path]]:
    tests = Path(pack_dir) / "tests"
    if not tests.is_dir():
        return []
    out = []
    for f in sorted(tests.iterdir(), key=lambda p: p.name):
        for suffix in (".answers.yaml", ".answers.yml", ".answers.json"):
            if f.is_file() and f.name.endswith(suffix):
                name = f.name[: -len(suffix)]
                out.append((name, f, tests / f"{name}.expected.txt"))
    return out


def _diff(expected: str, actual: str) -> str:
    lines = list(
        difflib.unified_diff(
            expected.splitlines(),
            actual.splitlines(),
            "expected",
            "rendered",
            lineterm="",
        )
    )
    if len(lines) > MAX_DIFF_LINES:
        lines = lines[:MAX_DIFF_LINES] + [f"... {len(lines) - MAX_DIFF_LINES} more"]
    return "\n".join(lines)


def _run_case(pack_dir: Path, answers_file: Path, expected_file: Path) -> CaseResult:
    from coquill_engine.commands.fill import fill_job, load_answers
    from coquill_engine.errors import CoquillError
    from coquill_engine.paths import discover
    from coquill_engine.template.compiler import compile_pack
    from coquill_engine.template.pack import load_pack

    name = answers_file.name.split(".answers.")[0]
    if not expected_file.is_file():
        return CaseResult(name, False, f"no expected text ({expected_file.name})")
    expected = expected_file.read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="coquill-test-") as tmp:
        root = Path(tmp)
        (root / "output").mkdir()
        copy = root / "templates" / pack_dir.name
        shutil.copytree(
            pack_dir, copy, ignore=shutil.ignore_patterns(".coquill", "~$*")
        )
        paths = discover(str(root))
        try:
            answers = load_answers(answers_file)
            pack = load_pack(pack_dir.name, [root / "templates"])
            compiled = compile_pack(pack)
            resp = fill_job(
                paths,
                pack,
                compiled,
                answers,
                ref=answers_file.name,
                command="test",
                draft=False,
                pdf=False,
            )
        except CoquillError as exc:
            return CaseResult(name, False, f"{exc.code}: {exc.message}")
        if resp.exit_code != 0:
            gaps = "; ".join(f"{g.field}: {g.reason}" for g in resp.gaps)
            return CaseResult(name, False, f"fill incomplete: {gaps}")
        txt = [o.path for o in resp.outputs if o.kind == "txt"]
        if not txt:
            return CaseResult(name, False, "fill produced no text rendition")
        path = Path(txt[0])
        if not path.is_absolute():
            path = root / path
        actual = path.read_text(encoding="utf-8")
    if actual == expected:
        return CaseResult(name, True)
    return CaseResult(name, False, _diff(expected, actual))


def run_pack_tests(pack_dir):
    """-> list of (name, passed, diff)."""
    pack_dir = Path(pack_dir)
    return [_run_case(pack_dir, a, e) for _name, a, e in cases(pack_dir)]


def run_library_tests(templates_dir) -> dict[str, list[CaseResult]]:
    """Every pack under ``templates_dir`` -> its results (AUT-12 library
    script). Nested libraries (a folder holding only folders) are walked."""
    return {p.name: run_pack_tests(p) for p in pack_dirs(Path(templates_dir))}


def pack_dirs(root: Path) -> list[Path]:
    """Pack folders under a templates folder, sorted, as ``lint --all``."""
    out: list[Path] = []
    for child in sorted(root.iterdir(), key=lambda p: p.name):
        if not child.is_dir() or child.name.startswith("."):
            continue
        entries = sorted(child.iterdir(), key=lambda p: p.name)
        files = any(e.is_file() and not e.name.startswith(".") for e in entries)
        dirs = any(e.is_dir() and not e.name.startswith(".") for e in entries)
        out.extend(pack_dirs(child) if dirs and not files else [child])
    return out
