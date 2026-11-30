"""S6 prove: round trip and unseen combinations (AUT-7). Owner: WP-J.

Renders each source's answer file (model-drafted YAML body) and compares with
the source on text, per-character formatting, pPr/numbering, tables,
sections and other parts; labels deviations KNOWN (plan rows), NOISE
(declared normalisations: edge whitespace) or UNEXPECTED. Renders branch
combinations no source shows (all gate assignments up to 16, then pairwise)
to text for reading. Zero UNEXPECTED is required before S7.

As built (WP-J):

* Body: ``{src1: {field: answer, ...}, src2: ...}``; every source that was
  not refused at intake needs an answer set. Answers go through the same
  path as ``fill`` (``commands.fill.answers_body`` + ``job.apply.apply_body``)
  into an in-memory job, rendered with ``render.renderer.render_job`` (no
  PDF) from the working template of S5 into ``prove/renders/<source_id>/``.
  An answer set with gaps raises ``IncompleteError`` (exit 3) naming them.
* Comparison (stdlib ``zipfile`` + ``ElementTree``, read only), per story
  part (body, headers, footers, footnotes, endnotes): paragraphs aligned on
  their text; then text, per-character formatting (``w:rPr`` without rsid
  attributes), ``w:pPr`` (``numbering`` when ``w:numPr`` differs), table
  shape and section properties; every other part byte for byte.
* Labels. NOISE: text equal after trimming the paragraph's edges ("edge
  whitespace"); a part the metadata scrub touches (``docProps/*``,
  ``word/settings.xml``, comment parts, ``[Content_Types].xml``, ``*.rels``
  ...: "metadata scrub (ENG-18)"). KNOWN: the base source's paragraph carries
  a plan entry that changes text (``remove_*``, ``wrap_condition``,
  ``insert_control``, ``loop_rows``, an inline condition), or only
  ``wrap_variable`` entries whose literal is form scaffolding (``[...]``,
  ``____``, ``…``) and the render equals the paragraph with each literal
  replaced by the answer as printed; for another source, a paragraph that a
  ``one_off`` or rejected proposal row cites as evidence. Everything else is
  UNEXPECTED, including a variable that renders differently from the
  precedent's literal.
* ``entry: S5`` (``adopt``): no source is under a plan, so there is no
  comparison; combinations are rendered from the first answer set, the
  pack's own tests run when ``authoring.packtest`` is built, and the report
  says "round trip: not applicable (adopted)".
* S6 is marked ``done`` with zero UNEXPECTED, else ``blocked``; freeze reads
  ``prove/roundtrip.json`` and refuses on any UNEXPECTED as well.
"""

from __future__ import annotations

import itertools
import re
import zipfile
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

ROUNDTRIP = "prove/roundtrip.json"
ANSWERS_DIR = "prove/answers"
RENDERS_DIR = "prove/renders"
MAX_FULL_COMBOS = 16

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
_STORY = re.compile(r"^word/(document|header\d*|footer\d*|footnotes|endnotes)\.xml$")
#: Parts the metadata scrub (or the Word writer around it) may change.
_SCRUB_PARTS = re.compile(
    r"^(docProps/.*|word/settings\.xml|word/comments.*\.xml|word/people\.xml"
    r"|word/webSettings\.xml|word/glossary/.*|customXml/.*|\[Content_Types\]\.xml"
    r"|.*\.rels)$"
)
_SCAFFOLD = re.compile(r"^\s*(\[.*\]|_{3,}|\.{3,}|…+)\s*\*?\s*$", re.S)
_TAG_NAME = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*(?:\||\}\})")
_TEXT_OPS = {
    "remove_alternative",
    "remove_scaffolding",
    "wrap_condition",
    "insert_control",
    "loop_rows",
}


def w(local: str) -> str:
    return "{%s}%s" % (_W, local)


# --- reading paragraphs with formatting ----------------------------------------

_SKIP = {
    w("del"),
    w("moveFrom"),
    w("delText"),
    w("instrText"),
    w("delInstrText"),
    w("pPr"),
    w("rPr"),
    w("tblPr"),
    w("sectPr"),
    "{%s}Fallback" % _MC,
    w("txbxContent"),
}


def _canon(el: ET.Element | None) -> str:
    """Canonical XML of a property element, rsid attributes dropped, children
    sorted (Word does not care about their order for comparison)."""
    if el is None:
        return ""

    def one(e: ET.Element) -> str:
        attrs = sorted(
            (k.rsplit("}", 1)[-1], v)
            for k, v in e.attrib.items()
            if "rsid" not in k.rsplit("}", 1)[-1].lower()
        )
        kids = sorted(one(c) for c in e if "rsid" not in c.tag.lower())
        return "<%s %s>%s</>" % (
            e.tag.rsplit("}", 1)[-1],
            " ".join(f"{k}={v}" for k, v in attrs),
            "".join(kids),
        )

    return one(el)


def _chars(p: ET.Element) -> list[tuple[str, str]]:
    """(character, run formatting) for the visible text of a paragraph."""
    out: list[tuple[str, str]] = []

    def walk(el: ET.Element, fmt: str) -> None:
        for child in el:
            tag = child.tag
            if tag in _SKIP:
                continue
            if tag == w("r"):
                walk(child, _canon(child.find(w("rPr"))))
            elif tag == w("t"):
                out.extend((c, fmt) for c in (child.text or ""))
            elif tag == w("tab"):
                out.append(("\t", fmt))
            elif tag in (w("br"), w("cr")):
                out.append(("\n", fmt))
            elif tag == w("noBreakHyphen"):
                out.append(("-", fmt))
            elif tag == w("p"):
                continue
            else:
                walk(child, fmt)

    walk(p, "")
    return out


class _Para:
    def __init__(self, index: int, el: ET.Element) -> None:
        self.index = index
        self.chars = _chars(el)
        self.text = "".join(c for c, _ in self.chars)
        ppr = el.find(w("pPr"))
        self.numpr = _canon(ppr.find(w("numPr"))) if ppr is not None else ""
        if ppr is not None:
            ppr = ET.fromstring(ET.tostring(ppr))
            for sub in list(ppr):
                if sub.tag in (w("numPr"), w("sectPr")):
                    ppr.remove(sub)
        self.ppr = _canon(ppr)


def _story_name(part: str) -> str:
    stem = part[len("word/") : -len(".xml")]
    return "body" if stem == "document" else stem


def _story_enum(part: str):
    from coquill_engine.schema.common import Story

    stem = _story_name(part)
    for prefix, story in (
        ("body", Story.BODY),
        ("header", Story.HEADER),
        ("footer", Story.FOOTER),
        ("footnotes", Story.FOOTNOTES),
        ("endnotes", Story.ENDNOTES),
    ):
        if stem.startswith(prefix):
            return story
    return Story.OTHER


def _tables(root: ET.Element) -> list[list[int]]:
    out = []
    for tbl in root.iter(w("tbl")):
        out.append([len(list(tr.findall(w("tc")))) for tr in tbl.findall(w("tr"))])
    return out


def _sections(root: ET.Element) -> list[str]:
    out = []
    for s in root.iter(w("sectPr")):
        s = ET.fromstring(ET.tostring(s))
        for sub in list(s):  # header/footer references carry relationship ids
            if sub.tag in (w("headerReference"), w("footerReference")):
                s.remove(sub)
        out.append(_canon(s))
    return out


# --- comparing ------------------------------------------------------------------


class _Labeller:
    """Decides KNOWN / NOISE / UNEXPECTED for one source."""

    def __init__(self, source_id: str, plan, table, displays: dict[str, str]) -> None:
        self.sid = source_id
        self.displays = displays
        self.entries: dict[str, list] = {}
        self.covered: dict[str, list[str]] = {}
        self.base = plan is not None and plan.base_source_id == source_id
        if self.base:
            for e in plan.entries:
                self.entries.setdefault(e.paragraph_id, []).append(e)
                if e.end_paragraph_id and e.end_paragraph_id != e.paragraph_id:
                    for pid in _pid_range(e.paragraph_id, e.end_paragraph_id):
                        self.covered.setdefault(pid, []).append(e.row_id)
        self.one_off: dict[str, list[str]] = {}
        if table is not None:
            from coquill_engine.authoring.proposal import effective_class

            for row in table.rows:
                if effective_class(row) not in ("one_off", "rejected"):
                    continue
                for ev in row.evidence:
                    if ev.source_id == source_id:
                        self.one_off.setdefault(ev.paragraph_id, []).append(row.id)

    def label(self, pid: str | None, before: str | None, after: str | None):
        """-> (label, reason)."""
        if before is not None and after is not None and before.strip() == after.strip():
            return "NOISE", "edge whitespace"
        if pid is None:
            return "UNEXPECTED", None
        if pid in self.covered:
            return "KNOWN", ", ".join(sorted(set(self.covered[pid])))
        entries = self.entries.get(pid, [])
        if entries:
            rows = ", ".join(sorted({e.row_id for e in entries}))
            if any(e.op in _TEXT_OPS or "{%" in (e.tag or "") for e in entries):
                return "KNOWN", rows
            if before is not None and after is not None:
                expected = self._expected(before, entries)
                if expected is not None and expected == after:
                    return "KNOWN", rows
                if expected is not None and expected.strip() == after.strip():
                    return "NOISE", "edge whitespace"
            return "UNEXPECTED", f"differs from plan rows {rows}"
        if pid in self.one_off:
            return "KNOWN", ", ".join(sorted(set(self.one_off[pid])))
        return "UNEXPECTED", None

    def _expected(self, before: str, entries) -> str | None:
        text = before
        for e in sorted(entries, key=lambda e: e.span[0], reverse=True):
            if e.op != "wrap_variable" or not _SCAFFOLD.match(e.literal or ""):
                return None
            m = _TAG_NAME.search(e.tag or "")
            if m is None or m.group(1) not in self.displays:
                return None
            if text[e.span[0] : e.span[1]] != e.literal:
                return None
            text = text[: e.span[0]] + self.displays[m.group(1)] + text[e.span[1] :]
        return text


def _pid_range(first: str, last: str) -> list[str]:
    head, _, a = first.rpartition("/")
    head2, _, b = last.rpartition("/")
    if head != head2 or not (a.isdigit() and b.isdigit()):
        return [first, last]
    return [f"{head}/{i:04d}" for i in range(int(a), int(b) + 1)]


def compare(source: Path, render: Path, labeller: _Labeller) -> list:
    """Deviations of ``render`` from ``source``."""
    from coquill_engine.schema.authoring import Deviation
    from coquill_engine.schema.common import SourceLocation

    devs: list[Deviation] = []
    with zipfile.ZipFile(source) as zs, zipfile.ZipFile(render) as zr:
        s_names, r_names = set(zs.namelist()), set(zr.namelist())
        stories = sorted(n for n in s_names | r_names if _STORY.match(n))
        for part in stories:
            story = _story_name(part)
            if part not in s_names or part not in r_names:
                devs.append(
                    _dev(
                        part,
                        None,
                        None,
                        "part",
                        part if part in s_names else None,
                        part if part in r_names else None,
                        labeller,
                        None,
                    )
                )
                continue
            s_root = ET.fromstring(zs.read(part))
            r_root = ET.fromstring(zr.read(part))
            devs += _compare_story(part, story, s_root, r_root, labeller)
            if _tables(s_root) != _tables(r_root):
                devs.append(
                    _dev(
                        part,
                        None,
                        None,
                        "table",
                        str(_tables(s_root)),
                        str(_tables(r_root)),
                        labeller,
                        None,
                        force=_has_rows(labeller),
                    )
                )
            if _sections(s_root) != _sections(r_root):
                devs.append(
                    _dev(
                        part,
                        None,
                        None,
                        "section",
                        "section properties",
                        "changed",
                        labeller,
                        None,
                    )
                )
        for name in sorted(s_names | r_names):
            if _STORY.match(name):
                continue
            a = zs.read(name) if name in s_names else None
            b = zr.read(name) if name in r_names else None
            if a == b:
                continue
            if _SCRUB_PARTS.match(name):
                devs.append(
                    Deviation(
                        location=SourceLocation(part=name, story=_other()),
                        kind="part",
                        before=None if a is None else f"{len(a)} bytes",
                        after=None if b is None else f"{len(b)} bytes",
                        label="NOISE",
                        reason="metadata scrub (ENG-18)",
                    )
                )
            else:
                devs.append(
                    Deviation(
                        location=SourceLocation(part=name, story=_other()),
                        kind="part",
                        before=None if a is None else f"{len(a)} bytes",
                        after=None if b is None else f"{len(b)} bytes",
                        label="UNEXPECTED",
                        reason=None,
                    )
                )
    return devs


def _has_rows(labeller: _Labeller) -> bool:
    return any(
        e.op == "loop_rows" or e.block in ("tr", "tc")
        for es in labeller.entries.values()
        for e in es
    )


def _other():
    from coquill_engine.schema.common import Story

    return Story.OTHER


def _dev(part, index, pid, kind, before, after, labeller, _p, *, force=None):
    from coquill_engine.schema.authoring import Deviation
    from coquill_engine.schema.common import SourceLocation

    if force is True:
        label, reason = "KNOWN", "loop or row plan entry"
    elif kind in ("text", "text_whitespace_only"):
        label, reason = labeller.label(pid, before, after)
    else:
        label, reason = labeller.label(pid, None, None)
    if kind == "text" and label == "NOISE":
        kind = "text_whitespace_only"
    return Deviation(
        location=SourceLocation(
            part=part,
            story=_story_enum(part),
            paragraph=index,
            path=pid,
            excerpt=(before or after or "")[:80] or None,
        ),
        kind=kind,
        before=before,
        after=after,
        label=label,
        reason=reason,
    )


def _compare_story(part, story, s_root, r_root, labeller) -> list:
    s = [_Para(i, p) for i, p in enumerate(s_root.iter(w("p")))]
    r = [_Para(i, p) for i, p in enumerate(r_root.iter(w("p")))]
    sid = labeller.sid

    def pid(i: int) -> str:
        return f"{sid}/{story}/{i:04d}"

    devs = []
    sm = SequenceMatcher(None, [p.text for p in s], [p.text for p in r], autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            for a, b in zip(s[i1:i2], r[j1:j2]):
                devs += _compare_equal(part, a, b, pid(a.index), labeller)
            continue
        pairs = list(zip(range(i1, i2), range(j1, j2)))
        for i, j in pairs:
            devs.append(
                _dev(part, i, pid(i), "text", s[i].text, r[j].text, labeller, None)
            )
        for i in range(i1 + len(pairs), i2):
            devs.append(_dev(part, i, pid(i), "text", s[i].text, None, labeller, None))
        for j in range(j1 + len(pairs), j2):
            # A paragraph only the render has: explained by the paragraph
            # before or after it in the source.
            near = [k for k in (i2 - 1, i2) if 0 <= k < len(s)]
            label_pid = next(
                (
                    pid(k)
                    for k in near
                    if pid(k) in labeller.covered or pid(k) in labeller.entries
                ),
                None,
            )
            devs.append(
                _dev(part, None, label_pid, "text", None, r[j].text, labeller, None)
            )
    return devs


def _compare_equal(part, a: _Para, b: _Para, pid: str, labeller) -> list:
    devs = []
    fa = [f for _, f in a.chars]
    fb = [f for _, f in b.chars]
    if fa != fb:
        k = (
            next(i for i, (x, y) in enumerate(zip(fa, fb)) if x != y)
            if any(x != y for x, y in zip(fa, fb))
            else min(len(fa), len(fb))
        )
        devs.append(
            _dev(
                part,
                a.index,
                pid,
                "formatting",
                f"at {k}: {fa[k] if k < len(fa) else ''}",
                f"at {k}: {fb[k] if k < len(fb) else ''}",
                labeller,
                None,
            )
        )
    if a.numpr != b.numpr:
        devs.append(
            _dev(part, a.index, pid, "numbering", a.numpr, b.numpr, labeller, None)
        )
    if a.ppr != b.ppr:
        devs.append(_dev(part, a.index, pid, "ppr", a.ppr, b.ppr, labeller, None))
    return devs


# --- scaffolding survivors (hard rule 1) ---------------------------------------


def _is_scaffold(entry, signals: dict[str, set[str]]) -> bool:
    lit = (entry.literal or "").strip()
    if not lit:
        return False
    if _SCAFFOLD.match(lit) or lit in ("[", "]"):
        return True
    sig = signals.get(entry.row_id, set())
    return any(s.startswith(("bracket", "underscore")) for s in sig) and (
        lit.startswith("[") or lit.endswith("]") or "___" in lit
    )


def _probes(text: str, entry) -> list[str]:
    """Pieces of the source paragraph that only the scaffolding of this entry
    makes: the opening bracket with what follows it, what precedes the
    closing bracket with it, a run of underscores."""
    s, e = entry.span
    lit = text[s:e]
    out = []
    if lit.startswith("["):
        out.append(text[s : s + 12])
    if lit.endswith("]"):
        out.append(text[max(0, e - 12) : e])
    if "___" in lit:
        out.append("___")
    return [p for p in out if p]


def _para_map(source: Path, render: Path, part: str) -> dict[int, str]:
    """Source paragraph index -> text of the render paragraph aligned with it."""
    out: dict[int, str] = {}
    with zipfile.ZipFile(source) as zs, zipfile.ZipFile(render) as zr:
        if part not in zs.namelist() or part not in zr.namelist():
            return out
        s = [
            _Para(i, p) for i, p in enumerate(ET.fromstring(zs.read(part)).iter(w("p")))
        ]
        r = [
            _Para(i, p) for i, p in enumerate(ET.fromstring(zr.read(part)).iter(w("p")))
        ]
    sm = SequenceMatcher(None, [p.text for p in s], [p.text for p in r], autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op in ("equal", "replace"):
            for i, j in zip(range(i1, i2), range(j1, j2)):
                out[i] = r[j].text
    return out


def scaffold_survivors(base: Path, render: Path, plan, table, where: str) -> list:
    """UNEXPECTED deviations for every plan row whose scaffolding (brackets,
    blanks) is still in a proving render at that row's paragraph. This does
    not trust S3: it reads the render."""
    from coquill_engine.schema.authoring import Deviation
    from coquill_engine.schema.common import SourceLocation

    signals: dict[str, set[str]] = {}
    if table is not None:
        for row in table.rows:
            signals[row.id] = {ev.signal or "" for ev in row.evidence}
    src_text: dict[str, dict[int, str]] = {}
    maps: dict[str, dict[int, str]] = {}
    out = []
    seen = set()
    by_para: dict[tuple[str, int], list] = {}
    for entry in plan.entries:
        if not _is_scaffold(entry, signals):
            continue
        sid, story, idx = entry.paragraph_id.split("/")
        part = "word/document.xml" if story == "body" else f"word/{story}.xml"
        if part not in maps:
            maps[part] = _para_map(base, render, part)
            with zipfile.ZipFile(base) as z:
                root = ET.fromstring(z.read(part))
            src_text[part] = {
                i: _Para(i, p).text for i, p in enumerate(root.iter(w("p")))
            }
        i = int(idx)
        rendered = maps[part].get(i)
        if rendered is None:
            continue
        for probe in _probes(src_text[part].get(i, ""), entry):
            key = (entry.row_id, entry.paragraph_id, probe)
            if probe in rendered and key not in seen:
                seen.add(key)
                out.append(
                    Deviation(
                        location=SourceLocation(
                            part=part,
                            story=_story_enum(part),
                            paragraph=i,
                            path=entry.paragraph_id,
                            excerpt=rendered[:80],
                        ),
                        kind="text",
                        before=probe,
                        after=rendered,
                        label="UNEXPECTED",
                        reason=f"scaffolding of {entry.row_id} survives in {where}",
                    )
                )
        by_para.setdefault((part, i), []).append(entry)
    # Bracket count per paragraph: the source's brackets minus those the
    # plan's scaffolding entries remove. More in the render means a bracket
    # survived or was added (a reworded branch, ``[{{ x }}]``).
    for (part, i), entries in sorted(by_para.items()):
        rendered = maps[part].get(i)
        if rendered is None:
            continue
        source = src_text[part].get(i, "")
        removed = sum(
            (e.literal or "").count("[") for e in entries if _is_scaffold(e, signals)
        )
        if rendered.count("[") > source.count("[") - removed:
            pid = entries[0].paragraph_id
            if any(d.location.path == pid for d in out):
                continue
            rows = ", ".join(sorted({e.row_id for e in entries}))
            out.append(
                Deviation(
                    location=SourceLocation(
                        part=part,
                        story=_story_enum(part),
                        paragraph=i,
                        path=pid,
                        excerpt=rendered[:80],
                    ),
                    kind="text",
                    before=source,
                    after=rendered,
                    label="UNEXPECTED",
                    reason=f"scaffolding of {rows} survives in {where} "
                    f"({rendered.count('[')} brackets, at most "
                    f"{source.count('[') - removed} expected)",
                )
            )
    return out


# --- rendering ---------------------------------------------------------------------


def _job_for(compiled, answers: dict, ref: str, *, now: str, today: str):
    from coquill_engine.commands.fill import answers_body, line_gaps
    from coquill_engine.job.apply import apply_body
    from coquill_engine.schema.job import JobFile

    job = JobFile(
        job_id="prove_" + re.sub(r"[^a-z0-9]+", "_", ref.lower()).strip("_"),
        pack=compiled.pack,
        template_sha256=compiled.template.sha256,
        overlay_sha256=compiled.overlay.sha256,
        compiled_cache_key=compiled.cache_key,
        unattended=True,
    )
    body, refused = answers_body(answers, compiled, ref)
    outcome = apply_body(job, compiled, body, now=now, today=today)
    lines = sorted(outcome.lines + refused, key=lambda r: r.lineno)
    return job, line_gaps(lines)


def _render(
    compiled,
    template: Path,
    answers: dict,
    ref: str,
    out_dir: Path,
    *,
    now: str,
    today: str,
    draft: bool,
):
    """-> (job, docx path, RenderOutcome)."""
    import shutil

    from coquill_engine.errors import IncompleteError
    from coquill_engine.render.renderer import render_job
    from coquill_engine.schema._base import to_jsonable

    job, gaps = _job_for(compiled, answers, ref, now=now, today=today)
    if gaps and not draft:
        names = ", ".join(g.field for g in gaps)
        raise IncompleteError(
            f"answers for {ref} cannot be used: {names}",
            hint="fix the listed answers and send the body again",
            details={"gaps": [to_jsonable(g) for g in gaps], "source": ref},
        )
    if out_dir.exists():
        shutil.rmtree(out_dir)
    outcome = render_job(job, compiled, template, out_dir, draft=draft, pdf=False)
    docx = next(out_dir / o.path for o in outcome.outputs if o.kind == "docx")
    return job, docx, outcome


def _displays(job, compiled) -> dict[str, str]:
    from coquill_engine.job.apply import display_value

    out = {}
    for name, entry in job.scalars.items():
        spec = compiled.fields.get(name)
        if spec is not None and entry.value is not None:
            out[name] = display_value(spec, entry.value)
    return out


def gate_choices(compiled) -> dict[str, list[Any]]:
    """Top-level boolean and choice fields the template tests -> their values."""
    from coquill_engine.render.checks import tested_names
    from coquill_engine.schema.common import FieldType

    out: dict[str, list[Any]] = {}
    for name in sorted(tested_names(compiled)):
        spec = compiled.fields.get(name)
        if spec is None:
            continue
        if spec.type is FieldType.BOOLEAN:
            out[name] = ["yes", "no"]
        elif spec.type is FieldType.CHOICE and spec.choices:
            out[name] = [c.key for c in spec.choices]
    return out


def assignments(gates: dict[str, list[Any]]) -> list[dict[str, Any]]:
    """Every assignment when there are at most 16, else a pairwise cover."""
    names = list(gates)
    if not names:
        return []
    total = 1
    for n in names:
        total *= len(gates[n])
    if total <= MAX_FULL_COMBOS:
        return [dict(zip(names, vals)) for vals in itertools.product(*gates.values())]
    # Greedy all-pairs: every value pair of every two gates appears once.
    needed = {
        (a, va, b, vb)
        for a, b in itertools.combinations(names, 2)
        for va in gates[a]
        for vb in gates[b]
    }
    out: list[dict[str, Any]] = []
    while needed:
        a, va, b, vb = sorted(needed, key=str)[0]
        row = {a: va, b: vb}
        for n in names:
            if n in row:
                continue
            best = max(
                gates[n],
                key=lambda v: sum(
                    1
                    for m, vm in row.items()
                    if (m, vm, n, v) in needed or (n, v, m, vm) in needed
                ),
            )
            row[n] = best
        out.append({n: row[n] for n in names})
        needed -= {(x, row[x], y, row[y]) for x, y in itertools.combinations(names, 2)}
    return out


def _shown_by_sources(jobs, gates) -> set[tuple]:
    from coquill_engine.job.apply import display_value  # noqa: F401 - same import path

    shown = set()
    for job in jobs:
        key = []
        for name in gates:
            entry = job.scalars.get(name)
            v = entry.value if entry is not None else None
            if isinstance(v, bool):
                v = "yes" if v else "no"
            key.append(v)
        shown.add(tuple(key))
    return shown


# --- the stage -----------------------------------------------------------------------


def prove(ws, answers: dict, *, now: str):
    """-> (RoundTripReport (prove/roundtrip.json), StageReport)."""
    from coquill_engine import util, yamlio
    from coquill_engine.authoring import enrich as enrich_mod
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.errors import GrammarError, NotImplementedYet, StateConflict
    from coquill_engine.render.context import today_for
    from coquill_engine.schema._base import dumps, to_jsonable
    from coquill_engine.schema.authoring import (
        ComboRender,
        RoundTripReport,
        RoundTripResult,
        StageReport,
    )
    from coquill_engine.word.text import docx_to_text

    wsmod.require_ready(ws.record, "S6")
    if not isinstance(answers, dict) or not answers:
        raise GrammarError(
            "the prove body maps each source id to its answers",
            hint="e.g. src1: {client_name: ...}",
        )
    adopted = ws.record.entry == "S5"
    sources = {s.source_id: s for s in ws.record.sources if not s.refused}
    if not adopted:
        unknown = sorted(set(answers) - set(sources))
        if unknown:
            raise GrammarError(
                "no such source: " + ", ".join(unknown),
                hint="sources: " + ", ".join(sorted(sources)),
            )
        missing = sorted(set(sources) - set(answers))
        if missing:
            raise StateConflict(
                "every source needs an answer set: missing " + ", ".join(missing),
                hint="add one answer set per source to the body",
            )
    for sid, ans in answers.items():
        if not isinstance(ans, dict):
            raise GrammarError(f"answers for {sid} must be a mapping of fields")

    compiled, working, _overlay, _findings = enrich_mod.working_compiled(ws)
    plan = enrich_mod.load_plan(ws)
    table = None
    if (ws.dir / "proposal.json").is_file():
        from coquill_engine.authoring.proposal import load_table

        table = load_table(ws)
    today = today_for(compiled).isoformat()
    report = RoundTripReport(template_sha256=compiled.template.sha256)
    base_docx = None
    if plan is not None and not adopted:
        base_docx = ws.dir / "sources" / f"{plan.base_source_id}.docx"
    survivors: list = []
    files = []
    jobs = []
    for sid in sorted(answers):
        ans = answers[sid]
        rel = f"{ANSWERS_DIR}/{sid}.yaml"
        (ws.dir / ANSWERS_DIR).mkdir(parents=True, exist_ok=True)
        util.atomic_write(ws.dir / rel, yamlio.dump(ans).encode("utf-8"))
        files.append(rel)
        job, docx, _out = _render(
            compiled,
            working,
            ans,
            sid,
            ws.dir / RENDERS_DIR / sid,
            now=now,
            today=today,
            draft=False,
        )
        jobs.append(job)
        files.append(str(docx.relative_to(ws.dir)))
        result = RoundTripResult(source_id=sid, answers_file=rel)
        if not adopted:
            labeller = _Labeller(sid, plan, table, _displays(job, compiled))
            result.deviations = compare(
                ws.dir / "sources" / f"{sid}.docx", docx, labeller
            )
        report.results.append(result)
        if base_docx is not None:
            survivors += scaffold_survivors(base_docx, docx, plan, table, sid)

    # Branch combinations no source shows, rendered to text for reading.
    gates = gate_choices(compiled)
    shown = _shown_by_sources(jobs, gates)
    base_answers = answers[sorted(answers)[0]]
    n = 0
    for assignment in assignments(gates):
        if tuple(assignment[g] for g in gates) in shown:
            continue
        n += 1
        ans = dict(base_answers)
        ans.update(assignment)
        out_dir = ws.dir / RENDERS_DIR / f"combo_{n:02d}"
        _job, docx, outcome = _render(
            compiled,
            working,
            ans,
            f"combo_{n:02d}",
            out_dir,
            now=now,
            today=today,
            draft=True,
        )
        rel = f"{RENDERS_DIR}/combo_{n:02d}.txt"
        util.atomic_write(ws.dir / rel, docx_to_text(docx).encode("utf-8"))
        if base_docx is not None:
            survivors += scaffold_survivors(
                base_docx, docx, plan, table, f"combo_{n:02d}"
            )
        report.combos.append(
            ComboRender(
                assignment=dict(assignment),
                text_path=rel,
                findings=[to_jsonable(f) for f in outcome.findings],
            )
        )
        files.append(rel)

    if survivors:
        holder = next(
            (r for r in report.results if r.source_id == plan.base_source_id),
            report.results[0],
        )
        holder.deviations.extend(survivors)

    summary = []
    pack_tests = None
    if adopted:
        summary.append("round trip: not applicable (adopted)")
        pack_dir = ws.paths.templates / ws.record.pack
        if (pack_dir / "tests").is_dir():
            try:
                from coquill_engine.authoring.packtest import run_pack_tests

                pack_tests = run_pack_tests(pack_dir)
            except NotImplementedYet:
                summary.append("pack tests: not run (`test` is not built yet)")
    util.atomic_write(ws.dir / ROUNDTRIP, dumps(report).encode("utf-8"))
    files.append(ROUNDTRIP)

    unexpected = sum(r.unexpected for r in report.results)
    if pack_tests:
        failed = [t[0] for t in pack_tests if not t[1]]
        summary.append(f"pack tests: {len(pack_tests) - len(failed)} passed")
        unexpected += len(failed)
    rows = [["source", "deviations", "known", "noise", "unexpected"]]
    for r in report.results:
        labels = [d.label for d in r.deviations]
        rows.append(
            [
                r.source_id,
                str(len(labels)),
                str(labels.count("KNOWN")),
                str(labels.count("NOISE")),
                str(labels.count("UNEXPECTED")),
            ]
        )
    for r in report.results:
        for d in r.deviations:
            if d.label == "UNEXPECTED" and len(summary) < 12:
                where = d.location.path or d.location.part
                summary.append(
                    f"UNEXPECTED {r.source_id} {where} {d.kind}: "
                    f"{_short(d.before)} -> {_short(d.after)}"
                )
    summary.append(
        f"{len(report.combos)} unseen branch combination(s) rendered to text: "
        "read them before freezing"
    )
    inputs = report.template_sha256[:32] + wsmod.sha256_json(answers)[:32]
    if unexpected:
        wsmod.mark_stage(ws.record, "S6", "blocked", now=now)
        ws.record.stages["S6"].note = f"{unexpected} unexpected deviation(s)"
        status = "blocked"
    else:
        wsmod.mark_stage(ws.record, "S6", "done", now=now, inputs_sha256=inputs)
        status = "done"
        summary.append(f"next: `author freeze {ws.id} --version 1.0.0`")
    stage = StageReport(
        stage="S6",
        status=status,
        summary=summary,
        table=rows,
        open_questions=[
            f"read {c.text_path}: "
            + ", ".join(f"{k}={v}" for k, v in c.assignment.items())
            for c in report.combos
        ][:10],
        files=files,
    )
    return report, stage


def _short(text: str | None, n: int = 50) -> str:
    if text is None:
        return "(none)"
    return repr(text if len(text) <= n else text[:n] + "…")
