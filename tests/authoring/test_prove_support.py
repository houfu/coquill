"""WP-J test support (no tests here): hand-built workspaces at S4 and the
spike 2 inputs. Everything is written under the caller's ``tmp_path``."""

from __future__ import annotations

import hashlib
import json
import re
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


def spike2_workspace(
    tmp_path: Path, *, pack: str = "nda", origin="executed NDA", base: Path = P1
):
    """A workspace with S0-S4 done on spike 2's P1 and the v4 plan, tagged by
    the real tagger (package I) and passing the invariant check."""
    from coquill_engine.schema._base import loads
    from coquill_engine.schema.authoring import TagPlan

    plan = loads(TagPlan, PLAN_V4.read_text(encoding="utf-8"))
    plan.base_sha256 = sha(base)
    return workspace_at_s4(tmp_path, base, plan, pack=pack, origin=origin)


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
    report = invariant.check(src, out, plan)
    assert report.result == "PASS"
    (ws.dir / "build" / "invariant.json").write_text(dumps(report), encoding="utf-8")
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


def skip_gate1_record(monkeypatch) -> None:
    """Hand-built workspaces carry a plan but no Gate 1 record (proposal,
    decisions, S3 events), so package H's ``verify_plan`` would refuse them.
    Unit tests of S5-S7 on such workspaces stand it in; the end-to-end tests
    run the real check."""
    from coquill_engine.authoring import proposal

    monkeypatch.setattr(proposal, "verify_plan", lambda ws: None)


# --- reversing a render: the answers a source implies (test helper) ---


def _doc_paras(docx):
    from coquill_engine.word.text import all_paragraphs, paragraph_text, parse

    with zipfile.ZipFile(docx) as z:
        return [
            paragraph_text(p)
            for p in all_paragraphs(parse(z.read("word/document.xml")))
        ]


_TAG = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_.]*)\s*\}\}")
_CTL = re.compile(r"^\{%p\s+(if|for|endif|endfor)\b\s*(.*?)\s*%\}$")


def _pattern(text):
    out, names, pos = "", [], 0
    for m in _TAG.finditer(text):
        out += re.escape(text[pos : m.start()])
        g = f"g{len(names)}"
        names.append(m.group(1))
        out += f"(?P<{g}>.*?)"
        pos = m.end()
    out += re.escape(text[pos:])
    return re.compile(out, re.S), names


def _match(text, src):
    rx, names = _pattern(text)
    m = rx.fullmatch(src)
    if m is None:
        return None
    return {n: m.group(f"g{i}") for i, n in enumerate(names)}


def derive_answers(template, source):
    """Reverse a render: the answers that make ``template`` say ``source``
    (test helper; plain paragraphs, {%p if %} blocks, {%p for %} loops)."""
    tt, st = _doc_paras(template), _doc_paras(source)
    answers, ptr = {}, [0]

    def body_end(i):
        depth = 0
        for k in range(i, len(tt)):
            m = _CTL.match(tt[k].strip())
            if m and m.group(1) in ("if", "for"):
                depth += 1
            elif m and m.group(1) in ("endif", "endfor"):
                depth -= 1
                if depth == 0:
                    return k
        raise ValueError("unclosed block")

    def seq(lines, at):
        """Match template lines at source index ``at``; -> (values, next) or None."""
        vals, j = {}, at
        for line in lines:
            if j >= len(st):
                return None
            got = _match(line, st[j])
            if got is None:
                return None
            vals.update(got)
            j += 1
        return vals, j

    def put(vals):
        for k, v in vals.items():
            answers.setdefault(k, v)

    i = 0
    while i < len(tt):
        m = _CTL.match(tt[i].strip())
        if m and m.group(1) == "if":
            end = body_end(i)
            body = tt[i + 1 : end]
            hit = seq(body, ptr[0])
            answers[m.group(2)] = "yes" if hit else "no"
            if hit:
                put(hit[0])
                ptr[0] = hit[1]
            i = end + 1
            continue
        if m and m.group(1) == "for":
            end = body_end(i)
            body = tt[i + 1 : end]
            name = m.group(2).split(" in ")[1].strip()
            items = []
            while True:
                hit = seq(body, ptr[0])
                if hit is None:
                    break
                items.append(
                    {
                        k.split(".", 1)[1]: v
                        for k, v in hit[0].items()
                        if k.startswith("item.")
                    }
                )
                ptr[0] = hit[1]
            answers[name] = items
            i = end + 1
            continue
        j = ptr[0]
        while j < len(st):
            got = _match(tt[i], st[j])
            if got is not None:
                put(got)
                ptr[0] = j + 1
                break
            j += 1
        i += 1
    return answers
