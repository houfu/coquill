"""Regenerate examples/ (the v4 example packs) through the engine's own commands.

    uv run python tools/make_examples.py           # rewrite examples/
    uv run python tools/make_examples.py --check   # rebuild in a temp dir, diff

Nothing in examples/ is written by hand. Each pack is produced the way an
author would produce it, in a throwaway project with ``COQUILL_NOW`` fixed:

* consulting_agreement: the spike 1 v3 pack (template + ``config.yaml``) ->
  ``migrate --write`` -> regression cases in ``tests/`` (the spike's two
  fictitious answer sets; expected text = v3's own render through
  ``word.text``) -> ``adopt`` -> ``author enrich`` (the drafted overlay as is)
  -> ``author prove`` -> ``author freeze --version 1.0.0``.
* bonterms_mutual_nda: the Bonterms Mutual NDA v3 pack -> ``adopt`` with the
  provenance its ``Readme.md`` states (CC BY 4.0) -> ``author enrich`` ->
  ``author prove`` with a fictitious answer set -> ``author freeze``.

The approver recorded by freeze is the fictitious "A. Reviewer". The compiled
cache (``.coquill/``) is not kept.
"""

from __future__ import annotations

import argparse
import filecmp
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
EXAMPLES = REPO / "examples"
CORPUS = REPO / "tests" / "corpus"
SPIKE1 = CORPUS / "spike1"
V3 = CORPUS / "v3_packs"
NOW = "2026-12-01T09:30:00Z"
APPROVER = "A. Reviewer"

CONSULTING_PROVENANCE = f"""confirmed_by: {APPROVER}
sources:
  consulting_agreement.docx:
    origin: "CoQuill development example: a consulting agreement template made in research spike 1 from two fictitious executed drafts"
    licence: MIT
    attribution: "CoQuill example pack. All parties, names and values are fictitious."
    share_scope: public
    reuse:
      basis: own_form
      quote: "our own example, fine to reuse"
!end
"""

BONTERMS_PROVENANCE = f"""confirmed_by: {APPROVER}
sources:
  Bonterms-Mutual-NDA.docx:
    origin: Bonterms Mutual NDA (Version 1.0), https://bonterms.com/
    licence: CC BY 4.0
    attribution: "Bonterms Mutual NDA (Version 1.0). (c) 2021. Free to use under CC BY 4.0."
    share_scope: public
    reuse:
      basis: public_licence
      quote: "Free to use under CC BY 4.0."
!end
"""

# Fictitious parties (no real person or company).
BONTERMS_ANSWERS = {
    "purpose": "evaluating a possible supply partnership",
    "effective_date": "1 March 2026",
    "term_of_nda": "two years",
    "confidentiality_period": "three years",
    "governing_law": "Singapore",
    "courts": "Singapore",
    "additional_terms": "None.",
    "party1_name": "Alder Systems Pte. Ltd.",
    "party1_signatory_name_and_title": "Jane Tan, Director",
    "party1_signing_date": "1 March 2026",
    "party2_name": "Birch Labs Pte. Ltd.",
    "party2_signatory_name_and_title": "Raj Kumar, CEO",
    "party2_signing_date": "2 March 2026",
}


BONTERMS_ANSWERS_2 = {
    "purpose": "discussing a joint bid for a port logistics tender",
    "effective_date": "15 April 2026",
    "term_of_nda": "one year",
    "confidentiality_period": "five years",
    "governing_law": "England and Wales",
    "courts": "London",
    "additional_terms": "Each party may disclose this NDA's existence to its auditors.",
    "party1_name": "Cedar Freight Ltd",
    "party1_signatory_name_and_title": "Sam Okafor, Managing Director",
    "party1_signing_date": "15 April 2026",
    "party2_name": "Fir Harbour Services LLP",
    "party2_signatory_name_and_title": "Lee Min, Partner",
    "party2_signing_date": "16 April 2026",
}


class Project:
    def __init__(self, root: Path) -> None:
        self.root = root
        (root / "templates").mkdir(parents=True)

    def run(self, *argv: str, stdin: str = "") -> dict:
        env = {k: v for k, v in os.environ.items() if not k.startswith("COQUILL_")}
        env.update(
            PYTHONPATH=os.pathsep.join([str(REPO / "engine"), str(REPO / "vendor")]),
            COQUILL_NOW=NOW,
        )
        proc = subprocess.run(
            [sys.executable, "-B", "-m", "coquill_engine", *argv, "--json"],
            input=stdin.encode("utf-8"),
            capture_output=True,
            env=env,
            cwd=self.root,
            timeout=600,
        )
        out = proc.stdout.decode("utf-8")
        if proc.returncode != 0:
            raise SystemExit(
                f"`{' '.join(argv)}` exited {proc.returncode}\n{out}\n"
                f"{proc.stderr.decode('utf-8', 'replace')}"
            )
        return json.loads(out)


def _yaml_mapping(name: str, answers: dict) -> str:
    sys.path[:0] = [str(REPO / "engine"), str(REPO / "vendor")]
    from coquill_engine import yamlio

    return yamlio.dump({name: answers}) + "!end\n"


def author_to_ready(project: Project, pack: str, provenance: str, answers: dict):
    project.run("adopt", pack, stdin=provenance)
    ws = f"author/{pack}"
    draft = (project.root / "authoring" / pack / "overlay.draft.yaml").read_text(
        encoding="utf-8"
    )
    sys.path[:0] = [str(REPO / "engine"), str(REPO / "vendor")]
    from coquill_engine import yamlio

    overlay = yamlio.load(draft)
    # The author reviews the drafted overlay and accepts every default it
    # carries (for a migrated pack these are the v2 config's own defaults).
    defaults = sorted(
        name
        for name, spec in (overlay.get("fields") or {}).items()
        if isinstance(spec, dict) and "default" in spec
    )
    body = {"overlay": overlay, "accept_defaults": defaults, "by": APPROVER}
    project.run("author", "enrich", ws, stdin=yamlio.dump(body) + "!end\n")
    project.run("author", "prove", ws, stdin=_yaml_mapping("src1", answers))
    project.run(
        "author",
        "freeze",
        ws,
        "--version",
        "1.0.0",
        stdin=f"by: {APPROVER}\n!end\n",
    )


def tidy(pack: Path) -> None:
    """Drop what an example does not need: the pre-freeze archive freeze keeps
    (``versions/unfrozen-*``) and a migrated pack's v2 ``config.yaml``."""
    for old in sorted((pack / "versions").glob("unfrozen-*")):
        shutil.rmtree(old)
    (pack / "config.yaml").unlink(missing_ok=True)


def add_case(project: Project, pack: Path, case: str, answers: Path, expected: str):
    """A named regression case beside freeze's generated ones (AUT-8)."""
    shutil.copy(answers, pack / "tests" / f"{case}.answers{answers.suffix}")
    (pack / "tests" / f"{case}.expected.txt").write_text(expected, encoding="utf-8")


def rendered_text(project: Project, pack: str, answers: Path) -> str:
    """docx_to_text of a fill in a scratch copy of the project."""
    data = project.run("fill", pack, "--answers", str(answers), "--no-pdf")
    txt = [o["path"] for o in data["outputs"] if o["kind"] == "txt"][0]
    path = Path(txt) if Path(txt).is_absolute() else project.root / txt
    if not path.exists():
        path = project.root / "output" / data["job"] / Path(txt).name
    return path.read_text(encoding="utf-8")


def consulting(project: Project) -> Path:
    sys.path[:0] = [str(REPO / "engine"), str(REPO / "vendor")]
    from coquill_engine.word.text import docx_to_text

    pack = project.root / "templates" / "consulting_agreement"
    pack.mkdir()
    for name in ("consulting_agreement.docx", "config.yaml"):
        shutil.copy(SPIKE1 / "pack" / name, pack / name)
    project.run("migrate", "consulting_agreement", "--write")
    tests = pack / "tests"
    tests.mkdir()
    for case in ("merlion_robotics", "northwind_hospitality"):
        shutil.copy(
            SPIKE1 / "pack" / f"answers_{case}.json", tests / f"{case}.answers.json"
        )
        (tests / f"{case}.expected.txt").write_text(
            docx_to_text(SPIKE1 / "v3_rendered" / f"{case}.docx"), encoding="utf-8"
        )
    answers = json.loads(
        (SPIKE1 / "pack" / "answers_merlion_robotics.json").read_text("utf-8")
    )
    author_to_ready(project, "consulting_agreement", CONSULTING_PROVENANCE, answers)
    tidy(pack)  # freeze keeps the named cases written before adopt
    project.run("lint", "consulting_agreement")
    project.run("test", "consulting_agreement")
    return pack


def bonterms(project: Project) -> Path:
    pack = project.root / "templates" / "bonterms_mutual_nda"
    shutil.copytree(V3 / "Bonterms_Mutual_NDA", pack)
    author_to_ready(
        project, "bonterms_mutual_nda", BONTERMS_PROVENANCE, BONTERMS_ANSWERS
    )
    tidy(pack)
    sys.path[:0] = [str(REPO / "engine"), str(REPO / "vendor")]
    from coquill_engine import yamlio

    for case, answers in (
        ("alder_birch", BONTERMS_ANSWERS),
        ("cedar_fir", BONTERMS_ANSWERS_2),
    ):
        src = project.root / f"{case}.answers.yaml"
        src.write_text(yamlio.dump(answers), encoding="utf-8")
        add_case(
            project,
            pack,
            case,
            src,
            rendered_text(project, "bonterms_mutual_nda", src),
        )
    project.run("lint", "bonterms_mutual_nda")
    project.run("test", "bonterms_mutual_nda")
    return pack


def generate(dest: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="coquill-examples-") as tmp:
        project = Project(Path(tmp) / "proj")
        for pack in (consulting(project), bonterms(project)):
            shutil.copytree(
                pack,
                dest / pack.name,
                ignore=shutil.ignore_patterns(".coquill", "__pycache__", ".DS_Store"),
            )


def tree(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="diff, do not write")
    args = parser.parse_args(argv)
    if args.check:
        with tempfile.TemporaryDirectory() as tmp:
            fresh = Path(tmp) / "examples"
            generate(fresh)
            want, have = tree(fresh), tree(EXAMPLES)
            problems = [f"missing: {p}" for p in sorted(want - have)]
            problems += [f"unexpected: {p}" for p in sorted(have - want)]
            problems += [
                f"differs: {p}"
                for p in sorted(want & have)
                if not filecmp.cmp(fresh / p, EXAMPLES / p, shallow=False)
            ]
            print("\n".join(problems) or "examples/ is current")
            return 1 if problems else 0
    if EXAMPLES.exists():
        shutil.rmtree(EXAMPLES)
    EXAMPLES.mkdir()
    generate(EXAMPLES)
    for p in sorted(tree(EXAMPLES)):
        print(p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
