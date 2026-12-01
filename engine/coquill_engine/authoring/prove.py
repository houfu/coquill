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


class Expectation:
    """What one source's render must say, paragraph by paragraph (DESIGN
    §12.6a).

    ``mode="precedent"`` (a precedent or a completed example): the render from
    the source's answers must equal the source's text. Allowed differences
    are exact spans: in the base, the spans the plan removes as scaffolding
    (``remove_scaffolding``, an inline ``remove_alternative``, the outer
    brackets of a bracketed option written inline) and a form placeholder a
    ``wrap_variable`` fills, read exactly as printed; in another source, the
    span a ``one_off`` or rejected row records for this source (the base's
    text stands instead), including a whole block present in only one of the
    two (the block may be extra or missing at exactly that text).

    ``mode="form"`` (a blank form with no completed example): the expected
    render is the form with each accepted row's span replaced by what that
    row's decision yields for the proof answers, computed from the decision
    (not from the template's tags); compared exactly.

    In both modes: loops and conditions change nothing unless a decision
    yields otherwise; a value written in another format in the source (the
    same canonical value) is NOISE and listed.
    """

    def __init__(
        self,
        source_id: str,
        plan,
        table,
        displays: dict[str, str],
        *,
        mode: str = "precedent",
        values: dict | None = None,
        entered: dict[str, str] | None = None,
    ) -> None:
        self.sid = source_id
        self.mode = mode
        self.displays = displays
        self.values = values or {}
        self.formats = [
            (displays[n], t)
            for n, t in (entered or {}).items()
            if n in displays and t and t != displays[n]
        ]
        self.spans: dict[str, list] = {}
        self.removed: dict[str, str] = {}  # pid -> row id (whole paragraph gone)
        self.subs_other: list[tuple[str, str, str, str]] = []  # pid, this, base, row
        self.allowed_extra: dict[str, str] = {}  # render text -> row
        self.allowed_missing: dict[str, str] = {}  # source text -> row
        self.rows = {r.id: r for r in table.rows} if table is not None else {}
        self.base = plan is not None and plan.base_source_id == source_id
        self.scrub = set(plan.scrub) if plan is not None else set()
        if self.base:
            for e in plan.entries:
                self.spans.setdefault(e.paragraph_id, []).append(e)
                self._block(e)
        elif table is not None and plan is not None:
            from coquill_engine.authoring.proposal import effective_class

            covered: dict[str, list[list[int]]] = {}
            for e in plan.entries:
                covered.setdefault(e.paragraph_id, []).append(list(e.span))
            for row in table.rows:
                if effective_class(row) not in ("one_off", "rejected"):
                    continue
                # A row inside an accepted row's span is not the innermost
                # row that decides what the render shows there.
                pid0 = row.evidence[0].paragraph_id if row.evidence else None
                span = row.where.span
                if span and any(
                    a < span[1] and span[0] < b for a, b in covered.get(pid0, [])
                ):
                    continue
                base_ev = [
                    ev for ev in row.evidence if ev.source_id == plan.base_source_id
                ]
                this_ev = [ev for ev in row.evidence if ev.source_id == source_id]
                if any(ev.signal in ("present", "absent") for ev in row.evidence):
                    for ev in base_ev:
                        if ev.signal == "present":
                            for line in ev.text.split("\n"):
                                self.allowed_extra[line] = row.id
                    for ev in this_ev:
                        if ev.signal == "present":
                            for line in ev.text.split("\n"):
                                self.allowed_missing[line] = row.id
                    continue
                base_text = base_ev[0].text if base_ev else ""
                for ev in this_ev:
                    if ev.text:
                        self.subs_other.append(
                            (ev.paragraph_id, ev.text, base_text, row.id)
                        )

    # -- whole paragraphs a form decision removes ----------------------------
    def _block(self, e) -> None:
        if self.mode != "form":
            return
        pids = _pid_range(e.paragraph_id, e.end_paragraph_id or e.paragraph_id)
        if e.op == "remove_scaffolding" and e.block in ("p", "tr", "tc"):
            for pid in pids:
                self.removed[pid] = e.row_id
        if e.op == "wrap_condition" and e.block in ("p", "tr", "tc"):
            m = re.match(
                r"\{%[ptrc]?\s+if\s+([A-Za-z_][A-Za-z0-9_]*)\s*%\}", e.tag or ""
            )
            if m and not self._truthy(m.group(1)):
                for pid in pids:
                    self.removed[pid] = e.row_id

    def _truthy(self, name: str) -> bool:
        v = self.values.get(name)
        return bool(v) and v not in ("no", "false")

    def _sub(self, e, text: str):
        """(start, end, replacement) for one plan entry, or None."""
        s, end = e.span
        if text[s:end] != e.literal:
            return None
        lit = e.literal or ""
        tag = e.tag or ""
        if (
            e.op == "wrap_variable"
            and tag
            and "{%" not in tag
            and "{{" not in tag
            and (self.mode == "form" or lit.startswith("["))
        ):
            # Bare words planned in place of the span (a bracket reworded as
            # an option, inside its block condition): S6 expects exactly the
            # author's recorded words there (DESIGN §25), nothing else.
            row = self.rows.get(e.row_id)
            words = (
                set(row.decision.wording.values()) if row and row.decision else set()
            )
            return (s, end, tag) if tag in words else None
        if e.op == "remove_scaffolding":
            return s, end, ""
        if e.op == "remove_alternative":
            return None if e.block in ("p", "tr", "tc") else (s, end, "")
        if self.mode == "form":
            return self._form_sub(e, s, end, lit)
        if e.op == "wrap_variable":
            if "{%" in (e.tag or ""):
                if lit.startswith("["):
                    # An option or choice written on a bracket of the source:
                    # the render shows what the decision yields (one
                    # alternative, the selected one, no brackets).
                    return self._form_sub(e, s, end, lit)
                return None
            if _SCAFFOLD.match(lit):
                m = _TAG_NAME.search(e.tag or "")
                if m is not None and m.group(1) in self.displays:
                    return s, end, self.displays[m.group(1)]
            return None
        return None

    def _form_sub(self, e, s: int, end: int, lit: str):
        """What the row's decision yields for the proof answers."""
        tag = e.tag or ""
        if e.op == "wrap_condition" and e.block == "inline":
            m = re.match(r"\{%\s+if\s+([A-Za-z_][A-Za-z0-9_]*)\s*%\}", tag)
            if m is None:
                return None
            return s, end, lit if self._truthy(m.group(1)) else ""
        if e.op != "wrap_variable":
            return None
        if "{%" not in tag:
            m = _TAG_NAME.search(tag)
            if m is not None and m.group(1) in self.displays:
                return s, end, self.displays[m.group(1)]
            return None
        m = re.search(r"\{%\s+if\s+([A-Za-z_][A-Za-z0-9_]*)", tag)
        row = self.rows.get(e.row_id)
        if m is None or row is None or row.decision is None:
            return None
        name, wording = m.group(1), dict(row.decision.wording)
        value = self.values.get(name)
        bracketed = lit.startswith("[") and "]" in lit
        inner = lit[1 : lit.index("]")] if bracketed else lit
        if set(wording) - {"true", "false"}:  # a choice: the selected key's wording
            if str(value) not in wording:
                return None
            return s, end, wording[str(value)]
        true = wording.get("true") or lit
        if bracketed and true in (lit, inner):
            true = inner
        return s, end, true if self._truthy(name) else wording.get("false", "")

    def expected(self, pid: str, text: str) -> tuple[str, list[str]]:
        """(expected text, row ids whose spans changed it)."""
        if pid in self.removed:
            return "", [self.removed[pid]]
        rows: list[str] = []
        subs = []
        for e in self.spans.get(pid, []):
            sub = self._sub(e, text)
            if sub is not None:
                subs.append((*sub, e.row_id))
        taken: list[tuple[int, int]] = []
        out = text
        for s, end, rep, row in sorted(subs, key=lambda x: (-x[0], x[1])):
            if any(s < b and a < end for a, b in taken):
                continue
            taken.append((s, end))
            out = out[:s] + rep + out[end:]
            rows.append(row)
        for opid, this, base_text, row in self.subs_other:
            if opid == pid and this in out:
                out = out.replace(this, base_text, 1)
                rows.append(row)
        return out, sorted(set(rows))

    def same_value_other_format(self, rendered: str, want: str) -> str | None:
        """When the render equals the expectation once each answer is written
        as the source wrote it: the formats that differ, else None."""
        alt, used = rendered, []
        for display, entered in self.formats:
            if display in alt:
                alt = alt.replace(display, entered)
                used.append(f"{entered!r} printed as {display!r}")
        return "; ".join(used) if used and alt == want else None


def _pid_range(first: str, last: str) -> list[str]:
    head, _, a = first.rpartition("/")
    head2, _, b = last.rpartition("/")
    if head != head2 or not (a.isdigit() and b.isdigit()):
        return [first, last]
    return [f"{head}/{i:04d}" for i in range(int(a), int(b) + 1)]


_DECLARED_PART = {
    "part:comments": re.compile(r"^word/comments.*\.xml$"),
    "part:people.xml": re.compile(r"^word/people\.xml$"),
    "part:webSettings.xml": re.compile(r"^word/webSettings\.xml$"),
}


def _dev(part, index, pid, kind, before, after, label, reason):
    from coquill_engine.schema.authoring import Deviation
    from coquill_engine.schema.common import SourceLocation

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


def _xml_equal(a: bytes, b: bytes) -> bool:
    """XML parts compare canonically (C14N): a re-serialised declaration,
    quotes or line ends are not a difference."""
    from coquill_engine.word import ox

    try:
        return ox.c14n(ox.parse_xml(a)) == ox.c14n(ox.parse_xml(b))
    except Exception:  # noqa: BLE001 - not well-formed: fall back to bytes
        return a == b


def compare(source: Path, render: Path, expect: Expectation) -> list:
    """Deviations of ``render`` from ``source`` (DESIGN §12.6, as amended)."""
    devs = []
    with zipfile.ZipFile(source) as zs, zipfile.ZipFile(render) as zr:
        s_names, r_names = set(zs.namelist()), set(zr.namelist())
        for part in sorted(n for n in s_names | r_names if _STORY.match(n)):
            if part not in s_names or part not in r_names:
                devs.append(
                    _dev(
                        part,
                        None,
                        None,
                        "part",
                        part if part in s_names else None,
                        part if part in r_names else None,
                        "UNEXPECTED",
                        None,
                    )
                )
                continue
            s_root = ET.fromstring(zs.read(part))
            r_root = ET.fromstring(zr.read(part))
            devs += _compare_story(part, _story_name(part), s_root, r_root, expect)
            if _tables(s_root) != _tables(r_root):
                devs.append(
                    _dev(
                        part,
                        None,
                        None,
                        "table",
                        str(_tables(s_root)),
                        str(_tables(r_root)),
                        "UNEXPECTED",
                        None,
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
                        "UNEXPECTED",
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
            if (
                a is not None
                and b is not None
                and name.endswith((".xml", ".rels"))
                and _xml_equal(a, b)
            ):
                continue
            noise = bool(_SCRUB_PARTS.match(name))
            declared = [
                item
                for item, rx in _DECLARED_PART.items()
                if item in expect.scrub and rx.match(name)
            ]
            if declared:
                label, reason = "KNOWN", "the plan declares it scrubbed: " + declared[0]
            elif noise:
                label, reason = "NOISE", "metadata scrub (ENG-18)"
            else:
                label, reason = "UNEXPECTED", None
            devs.append(
                _dev(
                    name,
                    None,
                    None,
                    "part",
                    None if a is None else f"{len(a)} bytes",
                    None if b is None else f"{len(b)} bytes",
                    label,
                    reason,
                )
            )
    return devs


def _compare_story(part, story, s_root, r_root, expect: Expectation) -> list:
    s = [_Para(i, p) for i, p in enumerate(s_root.iter(w("p")))]
    r = [_Para(i, p) for i, p in enumerate(r_root.iter(w("p")))]

    def pid(i: int) -> str:
        return f"{expect.sid}/{story}/{i:04d}"

    devs = []
    gone = [p for p in s if pid(p.index) in expect.removed]
    for p in gone:  # a decision removes the whole paragraph: KNOWN when absent
        devs.append(
            _dev(
                part,
                p.index,
                pid(p.index),
                "text",
                p.text,
                None,
                "KNOWN",
                expect.removed[pid(p.index)],
            )
        )
    s = [p for p in s if pid(p.index) not in expect.removed]
    exp = [expect.expected(pid(p.index), p.text) for p in s]

    def judge(i: int, rendered: str | None):
        want, rows = exp[i]
        src = s[i].text
        if rendered is None:  # the paragraph is not in the render
            if want == "":
                return _dev(
                    part,
                    s[i].index,
                    pid(s[i].index),
                    "text",
                    src,
                    None,
                    "KNOWN",
                    ", ".join(rows),
                )
            if src in expect.allowed_missing:
                return _dev(
                    part,
                    s[i].index,
                    pid(s[i].index),
                    "text",
                    src,
                    None,
                    "KNOWN",
                    expect.allowed_missing[src],
                )
            return _dev(
                part, s[i].index, pid(s[i].index), "text", src, None, "UNEXPECTED", None
            )
        if rendered == want:
            if rendered == src:
                return None
            return _dev(
                part,
                s[i].index,
                pid(s[i].index),
                "text",
                src,
                rendered,
                "KNOWN",
                ", ".join(rows),
            )
        if rendered.strip() == want.strip():
            return _dev(
                part,
                s[i].index,
                pid(s[i].index),
                "text_whitespace_only",
                src,
                rendered,
                "NOISE",
                "edge whitespace",
            )
        fmt = expect.same_value_other_format(rendered, want)
        if fmt is not None:
            return _dev(
                part,
                s[i].index,
                pid(s[i].index),
                "text",
                src,
                rendered,
                "NOISE",
                "same value, other format: " + fmt,
            )
        why = f"expected {_short(want)}" if want != src else None
        return _dev(
            part, s[i].index, pid(s[i].index), "text", src, rendered, "UNEXPECTED", why
        )

    sm = SequenceMatcher(None, [t for t, _ in exp], [p.text for p in r], autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        pairs = list(zip(range(i1, i2), range(j1, j2)))
        for i, j in pairs:
            d = judge(i, r[j].text)
            if d is not None:
                devs.append(d)
            if s[i].text == r[j].text:
                devs += _compare_equal(part, s[i], r[j], pid(s[i].index))
        for i in range(i1 + len(pairs), i2):
            devs.append(judge(i, None))
        for j in range(j1 + len(pairs), j2):
            row = expect.allowed_extra.get(r[j].text)
            devs.append(
                _dev(
                    part,
                    None,
                    None,
                    "text",
                    None,
                    r[j].text,
                    "KNOWN" if row else "UNEXPECTED",
                    row,
                )
            )
    return devs


def _compare_equal(part, a: _Para, b: _Para, pid: str) -> list:
    devs = []
    fa = [f for _, f in a.chars]
    fb = [f for _, f in b.chars]
    if fa != fb:
        diffs = [i for i, (x, y) in enumerate(zip(fa, fb)) if x != y]
        k = diffs[0] if diffs else min(len(fa), len(fb))
        devs.append(
            _dev(
                part,
                a.index,
                pid,
                "formatting",
                f"at {k}: {fa[k] if k < len(fa) else ''}",
                f"at {k}: {fb[k] if k < len(fb) else ''}",
                "UNEXPECTED",
                None,
            )
        )
    if a.numpr != b.numpr:
        devs.append(
            _dev(part, a.index, pid, "numbering", a.numpr, b.numpr, "UNEXPECTED", None)
        )
    if a.ppr != b.ppr:
        devs.append(_dev(part, a.index, pid, "ppr", a.ppr, b.ppr, "UNEXPECTED", None))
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


def _removed_brackets(text: str, entries) -> int:
    """How many ``[`` of the source paragraph the plan takes out: every
    position inside a removal span or a filled placeholder, and the opening
    bracket of a bracketed option written as one inline tag; counted once
    each (a ``wrap_condition`` removes nothing)."""
    gone: set[int] = set()
    for e in entries:
        s, end = e.span
        if text[s:end] != e.literal:
            continue
        lit = e.literal or ""
        if e.op == "remove_scaffolding" or (
            e.op == "remove_alternative" and e.block not in ("p", "tr", "tc")
        ):
            gone.update(range(s, end))
        elif e.op == "wrap_variable" and "{%" in (e.tag or ""):
            if lit.startswith("[") and lit.endswith("]"):
                gone.add(s)
        elif e.op == "wrap_variable" and _SCAFFOLD.match(lit):
            gone.update(range(s, end))
    return sum(1 for k in gone if 0 <= k < len(text) and text[k] == "[")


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
    plan_by_para: dict[tuple[str, int], list] = {}
    for entry in plan.entries:
        _sid, _story, _idx = entry.paragraph_id.split("/")
        _part = "word/document.xml" if _story == "body" else f"word/{_story}.xml"
        plan_by_para.setdefault((_part, int(_idx)), []).append(entry)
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
        removed = _removed_brackets(source, plan_by_para.get((part, i), []))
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
    return job, line_gaps(lines, job, compiled)  # unused: final reachability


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
    """Top-level boolean and choice fields the template tests, and every
    choice that prints its label (overlay wording the author must read) ->
    their values."""
    from coquill_engine.render.checks import tested_names
    from coquill_engine.schema.common import FieldType

    out: dict[str, list[Any]] = {}
    printed = {
        n
        for n, s in compiled.fields.items()
        if s.type is FieldType.CHOICE
        and (
            s.display == "label"
            or any(not re.match(r"^[A-Za-z][A-Za-z0-9_]*$", c.key) for c in s.choices)
        )
    }
    for name in sorted(tested_names(compiled) | printed):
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


NO_EXAMPLE = (
    "no completed example: the template was proved consistent with its plan, "
    "not against a filled document"
)


def source_kind(src, table) -> str:
    """``form`` | ``precedent`` | ``example``: the kind intake recorded
    (``SourceRecord.kind``). Until that field exists, a source that holds an
    accepted bracket or blank row is a form, any other a precedent."""
    kind = getattr(src, "kind", None)
    if kind:
        return kind
    return "form" if _form_rows(src.source_id, table) else "precedent"


def _form_rows(sid: str, table) -> list[str]:
    """Accepted rows whose evidence in ``sid`` is a bracket or a blank."""
    if table is None:
        return []
    from coquill_engine.authoring.proposal import effective_class

    out = []
    for row in table.rows:
        if effective_class(row) in ("rejected", "unknown"):
            continue
        if any(
            ev.source_id == sid
            and (ev.signal or "").startswith(("bracket", "underscore"))
            for ev in row.evidence
        ):
            out.append(row.id)
    return out


def roundtrip(ws, answers: dict, *, now: str, renders: Path):
    """The S6 comparison (DESIGN §12.6a), shared by prove and freeze (which
    re-runs it and never trusts ``prove/roundtrip.json``). Returns (report,
    jobs, files, notes). Writes renders under ``renders`` only."""
    from coquill_engine import util
    from coquill_engine.authoring import enrich as enrich_mod
    from coquill_engine.errors import GrammarError, StateConflict
    from coquill_engine.render.context import today_for
    from coquill_engine.schema._base import to_jsonable
    from coquill_engine.schema.authoring import (
        ComboRender,
        RoundTripReport,
        RoundTripResult,
    )
    from coquill_engine.word.text import docx_to_text

    if not isinstance(answers, dict) or not answers:
        raise GrammarError(
            "the prove body maps each source id to its answers",
            hint="e.g. src1: {client_name: ...}",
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
    adopted = ws.record.entry == "S5"
    sources = {s.source_id: s for s in ws.record.sources if not s.refused}
    kinds = {sid: source_kind(s, table) for sid, s in sources.items()}
    notes = []
    if not adopted:
        unknown = sorted(set(answers) - set(sources))
        if unknown:
            raise GrammarError(
                "no such source: " + ", ".join(unknown),
                hint="sources: " + ", ".join(sorted(sources)),
            )
        for sid, kind in sorted(kinds.items()):
            if kind == "form" and not _form_rows(sid, table):
                raise StateConflict(
                    f"{sid} is recorded as a blank form, but no accepted row is a "
                    "bracket or a blank in it",
                    hint="correct the source's kind at intake (precedent or "
                    "example), or decide its brackets and blanks",
                )
        has_example = "example" in kinds.values()
        needed = sorted(
            sid
            for sid, kind in kinds.items()
            if kind in ("precedent", "example") or not has_example
        )
        missing = [sid for sid in needed if sid not in answers]
        if missing:
            raise StateConflict(
                "every precedent and example needs an answer set (and a form "
                "with no completed example): missing " + ", ".join(missing),
                hint="add one answer set per source to the body",
            )
        if "form" in kinds.values() and not has_example:
            notes.append(NO_EXAMPLE)
    today = today_for(compiled).isoformat()
    report = RoundTripReport(template_sha256=compiled.template.sha256)
    base_docx = None
    if plan is not None and not adopted:
        base_docx = ws.dir / "sources" / f"{plan.base_source_id}.docx"
    survivors: list = []
    files: list[str] = []
    jobs = []
    for sid in sorted(answers):
        ans = answers[sid]
        job, docx, _out = _render(
            compiled,
            working,
            ans,
            sid,
            renders / sid,
            now=now,
            today=today,
            draft=False,
        )
        jobs.append(job)
        files.append(_rel(ws.dir, docx))
        result = RoundTripResult(
            source_id=sid, answers_file=f"{ANSWERS_DIR}/{sid}.yaml"
        )
        kind = kinds.get(sid)
        if not adopted and kind is not None:
            mode = "form" if kind == "form" else "precedent"
            if kind != "form" or not ("example" in kinds.values()):
                expect = Expectation(
                    sid,
                    plan,
                    table,
                    _displays(job, compiled),
                    mode=mode,
                    values={n: e.value for n, e in job.scalars.items()},
                    entered={
                        n: (e.entered or "")
                        for n, e in job.scalars.items()
                        if mode == "precedent"
                    },
                )
                result.deviations = compare(
                    ws.dir / "sources" / f"{sid}.docx", docx, expect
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
        _job, docx, outcome = _render(
            compiled,
            working,
            ans,
            f"combo_{n:02d}",
            renders / f"combo_{n:02d}",
            now=now,
            today=today,
            draft=True,
        )
        rel = renders / f"combo_{n:02d}.txt"
        util.atomic_write(rel, docx_to_text(docx).encode("utf-8"))
        if base_docx is not None:
            survivors += scaffold_survivors(
                base_docx, docx, plan, table, f"combo_{n:02d}"
            )
        report.combos.append(
            ComboRender(
                assignment=dict(assignment),
                text_path=_rel(ws.dir, rel),
                findings=[to_jsonable(f) for f in outcome.findings],
            )
        )
        files.append(_rel(ws.dir, rel))
    if survivors:
        holder = next(
            (r for r in report.results if r.source_id == plan.base_source_id),
            report.results[0],
        )
        holder.deviations.extend(survivors)
    return report, jobs, files, notes


def _rel(root: Path, path: Path) -> str:
    try:
        return Path(path).relative_to(root).as_posix()
    except ValueError:
        return Path(path).as_posix()


def stored_answers(ws) -> dict:
    """The answer sets S6 last proved with (``prove/answers/*.yaml``)."""
    from coquill_engine import yamlio

    folder = ws.dir / ANSWERS_DIR
    out = {}
    for f in sorted(folder.glob("*.yaml")) if folder.is_dir() else []:
        out[f.stem] = yamlio.load(f.read_text(encoding="utf-8")) or {}
    return out


def prove(ws, answers: dict, *, now: str):
    """-> (RoundTripReport (prove/roundtrip.json), StageReport)."""
    import shutil

    from coquill_engine import util, yamlio
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.errors import NotImplementedYet
    from coquill_engine.schema._base import dumps
    from coquill_engine.schema.authoring import StageReport

    wsmod.require_ready(ws.record, "S6")
    renders = ws.dir / RENDERS_DIR
    if renders.exists():
        shutil.rmtree(renders)
    report, jobs, files, notes = roundtrip(ws, answers, now=now, renders=renders)
    folder = ws.dir / ANSWERS_DIR
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    for sid in sorted(answers):
        util.atomic_write(
            folder / f"{sid}.yaml", yamlio.dump(answers[sid]).encode("utf-8")
        )
        files.insert(0, f"{ANSWERS_DIR}/{sid}.yaml")

    summary = list(notes)
    pack_tests = None
    adopted = ws.record.entry == "S5"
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
    formats = [
        f"{r.source_id} {d.location.path}: {d.reason}"
        for r in report.results
        for d in r.deviations
        if d.label == "NOISE" and (d.reason or "").startswith("same value")
    ]
    summary += [f"read: {x}" for x in formats[:5]]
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
