"""WP-J test support (no tests here): hand-built workspaces at S4 and the
spike 2 inputs. Everything is written under the caller's ``tmp_path``."""

from __future__ import annotations

import hashlib
import json
import shutil
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
S2 = REPO / "tests" / "corpus" / "spike2"
P1 = S2 / "precedents" / "p1_helios_grid_baker_finch_signed_2026-04.docx"
PLAN_V4 = S2 / "plan" / "tag_plan.v4.json"
ANSWERS_P1 = S2 / "roundtrip" / "answers_p1.json"
SPIKE2_TEMPLATE = S2 / "template" / "template.docx"
FORM = HERE / "fixtures" / "bracketed_form.docx"
NOW = "2026-12-01T09:00:00Z"


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def project(tmp_path: Path):
    from coquill_engine.paths import discover

    root = tmp_path / "proj"
    (root / "templates").mkdir(parents=True, exist_ok=True)
    return discover(str(root))


def spike2_workspace(tmp_path: Path, *, pack: str = "nda", origin="executed NDA"):
    """A workspace with S0-S4 done on spike 2's P1 and the v4 plan, tagged by
    the real tagger (package I) and passing the invariant check."""
    from coquill_engine.schema._base import loads
    from coquill_engine.schema.authoring import TagPlan

    plan = loads(TagPlan, PLAN_V4.read_text(encoding="utf-8"))
    return workspace_at_s4(tmp_path, P1, plan, pack=pack, origin=origin)


def form_texts() -> list[str]:
    from coquill_engine.authoring import tagger
    from coquill_engine.word import ox

    root = ox.open_package(FORM).xml("word/document.xml")
    return [tagger.para_text(p) for p in tagger.paragraphs(root)]


def form_entry(row: str, op: str, idx: int, literal: str, tag: str = ""):
    """A PlanEntry on the bracketed form (base src1)."""
    from coquill_engine.schema.authoring import PlanEntry

    text = form_texts()[idx]
    start = text.index(literal)
    return PlanEntry(
        row,
        op,
        "src1/body/%04d" % idx,
        [start, start + len(literal)],
        literal,
        tag,
        text,
    )


def form_workspace(tmp_path: Path, entries: list, *, pack: str = "services"):
    from coquill_engine.schema.authoring import TagPlan

    plan = TagPlan("src1", sha(FORM), entries)
    return workspace_at_s4(tmp_path, FORM, plan, pack=pack, origin="test form")


def workspace_at_s4(tmp_path: Path, base: Path, plan, *, pack: str, origin: str):
    """A workspace with S0-S4 done: ``base`` as src1, ``plan`` tagged by the
    real tagger (package I) and passing the invariant check."""
    from coquill_engine.authoring import invariant, tagger
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.schema._base import dumps
    from coquill_engine.schema.authoring import ReuseConfirmation, SourceRecord

    paths = project(tmp_path)
    ws = wsmod.create(paths, pack, now=NOW)
    ws.dir.mkdir(parents=True, exist_ok=True)
    (ws.dir / "sources").mkdir()
    src = ws.dir / "sources" / "src1.docx"
    shutil.copy2(base, src)
    ws.record.sources.append(
        SourceRecord(
            source_id="src1",
            original_name=base.name,
            sha256=sha(src),
            size=src.stat().st_size,
            copied_at=NOW,
            role="base",
            origin=origin,
            share_scope="private",
            reuse=ReuseConfirmation(
                by="Pat Example", at=NOW, basis="own_form", quote="our own NDA"
            ),
        )
    )
    (ws.dir / "plan.json").write_text(dumps(plan), encoding="utf-8")
    out = ws.dir / "build" / "template.docx"
    out.parent.mkdir(parents=True)
    tagger.apply_plan(src, plan, out)
    assert invariant.check(src, out, plan).result == "PASS"
    for s in ("S0", "S1", "S2", "S3", "S4"):
        wsmod.mark_stage(ws.record, s, "done", now=NOW, inputs_sha256=s)
    wsmod.save(paths, ws)
    return paths, ws


def p1_answers() -> dict:
    return {k: str(v) for k, v in json.loads(ANSWERS_P1.read_text("utf-8")).items()}


def overlay_text(**extra_fields: str) -> str:
    lines = [
        "coquill: 3",
        "meta: {display_name: Mutual NDA, category: legal}",
        "fields:",
        "  purpose: {label: Purpose, help: What the parties are evaluating}",
        "  effective_date: {label: Effective date, format: d MMMM yyyy}",
    ]
    for name, spec in extra_fields.items():
        lines.append(f"  {name}: {spec}")
    return "\n".join(lines) + "\n"


def replace_in_part(docx: Path, part: str, old: str, new: str) -> None:
    """Rewrite one XML part of a .docx in place (tests only, tmp copies)."""
    tmp = docx.with_suffix(".tmp")
    with zipfile.ZipFile(docx) as zin, zipfile.ZipFile(tmp, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename == part:
                text = data.decode("utf-8")
                assert old in text, (part, old)
                data = text.replace(old, new, 1).encode("utf-8")
            zout.writestr(info, data)
    tmp.replace(docx)


def run_stages(ws, *, overlay: str | None = None, answers: dict | None = None):
    """enrich then prove with the given (or default) inputs; returns the
    (RoundTripReport, StageReport) of prove."""
    from coquill_engine.authoring.enrich import enrich
    from coquill_engine.authoring.prove import prove

    rep = enrich(ws, overlay or overlay_text(), now=NOW)
    assert rep.status == "done", rep.summary
    return prove(ws, {"src1": answers or p1_answers()}, now=NOW)
