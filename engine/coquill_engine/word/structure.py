"""ENG-17 structural checks on rendered output, and the compile-time lint
that predicts them. Owner: WP-C2. Output checks use zipfile + ElementTree only.

Three public functions:

* :func:`check_output` -- after every render: the structures Word treats as
  corrupt (report 13 §3) plus leftover tags, blank residue and scaffolding
  (ENG-4). Returns OUT findings; a clean render returns ``[]``.
* :func:`lint_structure` -- at compile time, from :class:`ParagraphFacts`
  only (so it works with either reader): DOC findings.
* :func:`paragraph_facts` -- a stdlib (ElementTree) gatherer of
  :class:`ParagraphFacts` for one part's XML, *before* any tag join. The
  docxtpl reader may use it; the tests use it on the report 13 probes.

How condition and loop ranges are found: :class:`TreeNode` records where a
block starts but not where it ends, so :func:`lint_structure` stack-matches the
block tags (``{%p if %}`` ... ``{%p endif %}``, ``{%tr for %}`` ...) in
``ParagraphFacts.raw_text``. The compiled tree is accepted for the contract's
sake and is not needed for any check.
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path
from typing import Iterable
from xml.etree import ElementTree as ET

from coquill_engine.schema.common import SourceLocation, Story
from coquill_engine.schema.compiled import TreeNode
from coquill_engine.schema.lint import Finding
from coquill_engine.schema.reader import (
    RENDERED_PROPERTIES,
    ParagraphFacts,
    TemplateSource,
)
from coquill_engine.word.text import (
    MC_NS,
    W14_NS,
    _cells,
    _rows,
    all_paragraphs,
    local,
    paragraph_text,
    parse,
    story_parts,
    wq,
)

# --- patterns ----------------------------------------------------------------

TAG_RE = re.compile(r"\{\{.*?\}\}|\{%.*?%\}|\{#.*?#\}", re.S)
_TAG_OPEN = re.compile(r"\{\{|\{%|\{#")
_LEFTOVER = re.compile(r"\{\{.*?\}\}|\{%.*?%\}|\{#.*?#\}|\{\{|\}\}|\{%|%\}", re.S)
_FULLWIDTH = re.compile(r"｛\s*[｛%][^\n]{0,80}?[｝%]\s*｝|｛\s*[｛%]|[%｝]\s*｝")
_BLOCK_TAG = re.compile(
    r"\{%-?\s*(?:(p|tr|tc|r)\s+)?(if|elif|else|endif|for|endfor)\b", re.S
)
#: String literals inside a tag (straight or curly quotes); a dash in one is data.
_FULLWIDTH_PCT = re.compile(r"[{｛]\s*％[^\n]{0,80}?％\s*[}｝]|[{｛]\s*％|％\s*[}｝]")
_ZW = "\u200b\u200c\u200d\u2060\ufeff"
_ZERO_WIDTH = re.compile(
    r"\{[%s]+[{%%#]|[}%%#][%s]+\}|\{[{%%#][^{}]*?[%s][^{}]*?[}%%#]\}" % (_ZW, _ZW, _ZW)
)
_STRING_LIT = re.compile(r"'[^']*'|\"[^\"]*\"|“[^”]*”|‘[^’]*’")
_SCAFFOLD = re.compile(
    r"\[\s*(?:insert|enter|specify|name of|details of|●|•|\*+|…|\.{3,}|_{2,})[^\]\n]{0,80}\]"
    r"|\bdelete as (?:appropriate|applicable)\b"
    r"|\[?\s*drafting note\b[^\]\n]{0,80}\]?",
    re.I,
)
_TYPED_XREF = re.compile(
    r"\b(?:clause|section|schedule|paragraph)\s+\d+(?:\.\d+)*", re.I
)

XREF_FIELDS = ("REF", "PAGEREF", "NOTEREF")
DATE_FIELDS = ("DATE", "TIME", "SAVEDATE", "PRINTDATE")

#: docxtpl / python-docx property names -> the core.xml element names that
#: DEFAULT_SCRUB uses (python-docx: author = dc:creator, comments =
#: dc:description).
CORE_ALIASES = {
    "core:author": "core:creator",
    "core:comments": "core:description",
    "core:last_modified_by": "core:lastModifiedBy",
    "core:last_printed": "core:lastPrinted",
    "core:content_status": "core:contentStatus",
}
_DOC021_ITEMS = (
    "core:creator",
    "core:lastModifiedBy",
    "core:title",
    "core:subject",
    "core:keywords",
    "core:description",
    "core:category",
)


def _make(code: str, **kw) -> Finding:
    from coquill_engine.lint.registry import make

    return make(code, **kw)


# =============================================================================
# Output checks
# =============================================================================


def _loc(
    part: str, paragraph: int | None = None, path: str | None = None, excerpt=None
):
    from coquill_engine.word.parts import story_of

    return SourceLocation(
        part=part,
        story=story_of(part),
        paragraph=paragraph,
        path=path,
        excerpt=excerpt,
    )


def _block_children(el: ET.Element) -> list[ET.Element]:
    """Block-level children, looking through sdt/customXml wrappers."""
    out: list[ET.Element] = []
    for child in el:
        t = child.tag
        if t in (wq("p"), wq("tbl")):
            out.append(child)
        elif t in (wq("sdt"), wq("sdtContent"), wq("customXml")):
            out.extend(_block_children(child))
    return out


def _table_paths(root: ET.Element) -> dict[int, str]:
    """id(element) -> "tbl<i>/tr<j>/tc<k>" for every tbl, tr and tc."""
    paths: dict[int, str] = {}
    for i, tbl in enumerate(root.iter(wq("tbl"))):
        paths[id(tbl)] = "tbl%d" % i
        for j, tr in enumerate(_rows(tbl)):
            paths[id(tr)] = "tbl%d/tr%d" % (i, j)
            for k, tc in enumerate(_cells(tr)):
                paths[id(tc)] = "tbl%d/tr%d/tc%d" % (i, j, k)
    return paths


def _sections(root: ET.Element) -> int:
    body = root.find(wq("body"))
    if body is None:
        return 0
    n = 0
    for el in body.iter(wq("sectPr")):
        n += 1
    return n


def count_sections(docx: Path) -> int:
    """Section breaks (``w:sectPr``) in the body of a .docx. The renderer
    passes the template's count as ``check_output(expected_sections=)``:
    DOC009 keeps section breaks out of conditional and repeated paragraphs,
    so every branch of a lint-clean template has the template's count."""
    with zipfile.ZipFile(docx) as z:
        return _sections(parse(z.read("word/document.xml")))


def _parent_of(root: ET.Element, target: ET.Element) -> ET.Element | None:
    for el in root.iter():
        for c in el:
            if c is target:
                return el
    return None


def _story_word(stem: str) -> str:
    return "header" if stem.startswith("header") else "footer"


def _dupes(values: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for v in values:
        counts[v] = counts.get(v, 0) + 1
    return {k: c for k, c in counts.items() if c > 1}


_REVISION_TAGS = (
    "ins",
    "del",
    "moveFrom",
    "moveTo",
    "rPrChange",
    "pPrChange",
    "sectPrChange",
    "tblPrChange",
    "trPrChange",
    "tcPrChange",
    "cellIns",
    "cellDel",
    "cellMerge",
    "numberingChange",
)
_RESIDUE_BLOCKERS = {
    "drawing",
    "pict",
    "object",
    "fldChar",
    "fldSimple",
    "sym",
    "br",
    "tab",
    "footnoteReference",
    "endnoteReference",
    "sectPr",
}


def _is_residue(p: ET.Element) -> bool:
    """A paragraph whose text runs exist but are empty: Word never writes an
    empty ``w:t``; a tag that rendered to nothing leaves one."""
    ts = [t for t in p.iter(wq("t"))]
    if not ts or not any((t.text or "") == "" for t in ts):
        return False
    if paragraph_text(p).strip():
        return False
    return not any(local(el.tag) in _RESIDUE_BLOCKERS for el in p.iter())


def check_output(
    docx: Path,
    *,
    expected_sections: int | None = None,
    literal_values: Iterable[str] = (),
) -> list[Finding]:
    """OUT003 empty cell, OUT004 rowless table, OUT005 duplicate bookmark /
    comment / revision / footnote-reference / w14:paraId ids and bookmark
    names, OUT006 orphan range ends, OUT007 section count, OUT009 text-box
    Choice/Fallback disagreement, OUT001 leftover tags (ASCII and look-alikes),
    OUT002 blank residue, OUT008 scaffolding residue.

    ``expected_sections``: the template's section count (``sectPr`` elements
    in the body). Because DOC009 forbids a section break in conditional or
    repeated paragraphs, every branch of a lint-clean template has exactly
    that many; the renderer passes it. When None, OUT007 is not checked.
    OUT002 counts paragraphs whose text runs exist but are all empty strings
    (what a tag rendering to nothing leaves). OUT008 looks for bracketed
    placeholders (``[insert ...]``, ``[●]``), "delete as appropriate" and
    drafting notes; plain underscores are not flagged (signature lines).

    ``literal_values``: display strings of the job's answers that contain
    tag-like text (ENG-3: tag syntax in an answer renders literally). A
    leftover-tag match is ignored only when it lies wholly inside an
    occurrence of one of these strings in the same paragraph's visible text
    (or the same core property's value); anything else still fires OUT001.
    Matching is on visible text: runs are concatenated first (so run
    boundaries do not matter), XML escaping is already undone by the parser
    (pass the answer unescaped, as normalised and displayed), ``w:br`` reads
    as ``\n`` and ``w:tab`` as ``\t``. An answer cannot span paragraphs.
    """
    literals = [v for v in literal_values if v]
    findings: list[Finding] = []
    with zipfile.ZipFile(docx) as z:
        names = z.namelist()
        parts = story_parts(names, comments=True)
        roots = {p: parse(z.read(p)) for p in parts}
        core = (
            parse(z.read("docProps/core.xml")) if "docProps/core.xml" in names else None
        )

        note_refs: dict[str, list[str]] = {"footnote": [], "endnote": []}
        residue = 0
        residue_first: SourceLocation | None = None
        leftovers: list[tuple[str, SourceLocation]] = []
        scaffold: list[tuple[str, SourceLocation]] = []

        for part, root in roots.items():
            stem = part[len("word/") : -len(".xml")]
            tpaths = _table_paths(root)
            # OUT003 / OUT004
            for tc in root.iter(wq("tc")):
                blocks = _block_children(tc)
                if not blocks or blocks[-1].tag != wq("p"):
                    where = "%s %s" % (stem, tpaths.get(id(tc), "?"))
                    findings.append(
                        _make(
                            "OUT003",
                            location=_loc(part, path=tpaths.get(id(tc))),
                            where=where,
                        )
                    )
            for tbl in root.iter(wq("tbl")):
                if not _rows(tbl):
                    where = "%s %s" % (stem, tpaths.get(id(tbl), "?"))
                    findings.append(
                        _make(
                            "OUT004",
                            location=_loc(part, path=tpaths.get(id(tbl))),
                            where=where,
                        )
                    )
            # OUT005 per part: bookmark ids and names, comment ranges
            bm_ids = [el.get(wq("id")) for el in root.iter(wq("bookmarkStart"))]
            bm_names = [el.get(wq("name")) for el in root.iter(wq("bookmarkStart"))]
            for kind, values in (
                ("bookmark", bm_ids),
                ("bookmark name", bm_names),
                (
                    "comment",
                    [el.get(wq("id")) for el in root.iter(wq("commentRangeStart"))],
                ),
                (
                    "comment reference",
                    [el.get(wq("id")) for el in root.iter(wq("commentReference"))],
                ),
            ):
                for value, count in sorted(_dupes([v for v in values if v]).items()):
                    findings.append(
                        _make(
                            "OUT005",
                            location=_loc(part),
                            subject=kind,
                            kind=kind,
                            id=value,
                            count=count,
                        )
                    )
            if stem == "comments":
                ids = [el.get(wq("id")) for el in root if el.tag == wq("comment")]
                for value, count in sorted(_dupes([v for v in ids if v]).items()):
                    findings.append(
                        _make(
                            "OUT005",
                            location=_loc(part),
                            subject="comment",
                            kind="comment",
                            id=value,
                            count=count,
                        )
                    )
            # OUT006 orphan range ends
            for kind, start, end in (
                ("bookmark", "bookmarkStart", "bookmarkEnd"),
                ("comment", "commentRangeStart", "commentRangeEnd"),
                ("move-from range", "moveFromRangeStart", "moveFromRangeEnd"),
                ("move-to range", "moveToRangeStart", "moveToRangeEnd"),
            ):
                starts = {el.get(wq("id")) for el in root.iter(wq(start))}
                ends = {el.get(wq("id")) for el in root.iter(wq(end))}
                for rid in sorted(ends - starts, key=str):
                    findings.append(
                        _make(
                            "OUT006",
                            location=_loc(part),
                            subject=kind,
                            kind=kind,
                            id=rid,
                        )
                    )
                for rid in sorted(starts - ends, key=str):
                    f = _make(
                        "OUT006",
                        location=_loc(part),
                        subject=kind,
                        kind=kind,
                        id=rid,
                        side="start",
                    )
                    f.message = "A %s start has no end (id %s)." % (kind, rid)
                    findings.append(f)
            # OUT014 section properties out of place
            if stem == "document":
                body = root.find(wq("body"))
                if body is not None:
                    kids = [c for c in body]
                    body_sect = [c for c in kids if c.tag == wq("sectPr")]
                    misplaced = (body_sect and kids[-1].tag != wq("sectPr")) or len(
                        body_sect
                    ) > 1
                    for sp in body.iter(wq("sectPr")):
                        par = _parent_of(body, sp)
                        if par is not body and (par is None or par.tag != wq("pPr")):
                            misplaced = True
                    if misplaced:
                        findings.append(_make("OUT014", location=_loc(part)))
            # OUT011 rows with no cell; OUT012 empty header/footer/note;
            # OUT013 text outside a run
            for tr in root.iter(wq("tr")):
                if not _cells(tr):
                    findings.append(
                        _make("OUT011", location=_loc(part, path=tpaths.get(id(tr))))
                    )
            if stem.startswith(("header", "footer")):
                if not any(
                    b.tag == wq("p") for b in _block_children(root)
                ) and not list(root.iter(wq("p"))):
                    findings.append(
                        _make("OUT012", location=_loc(part), story=_story_word(stem))
                    )
            if stem in ("footnotes", "endnotes"):
                for note in root:
                    if note.tag in (wq("footnote"), wq("endnote")) and not list(
                        note.iter(wq("p"))
                    ):
                        f = _make(
                            "OUT012",
                            location=_loc(part),
                            story=local(note.tag),
                            id=note.get(wq("id")),
                        )
                        findings.append(f)
            _holders = {wq("p"), wq("body"), wq("tc"), wq("tr"), wq("tbl")}
            for el in (x for x in root.iter() if x.tag in _holders):
                stray = (el.text or "") + "".join((c.tail or "") for c in el)
                if stray.strip():
                    findings.append(
                        _make(
                            "OUT013",
                            location=_loc(part, path=tpaths.get(id(el))),
                            excerpt=stray.strip()[:60],
                        )
                    )
            # paraId and revision ids, per part (Word's own files are not
            # known to keep them unique across parts, so no cross-part check)
            para_ids: list[str] = []
            revision_ids: list[str] = []
            for el in root.iter():
                pid = el.get("{%s}paraId" % W14_NS)
                if pid:
                    para_ids.append(pid)
                lt = local(el.tag)
                if el.tag == wq(lt) and lt in _REVISION_TAGS and el.get(wq("id")):
                    revision_ids.append(el.get(wq("id")))
            for kind, values in (("w14:paraId", para_ids), ("revision", revision_ids)):
                for value, count in sorted(_dupes(values).items()):
                    findings.append(
                        _make(
                            "OUT005",
                            location=_loc(part),
                            subject=kind,
                            kind=kind,
                            id=value,
                            count=count,
                        )
                    )
            if stem != "footnotes" and stem != "endnotes":
                for kind in ("footnote", "endnote"):
                    note_refs[kind].extend(
                        el.get(wq("id")) for el in root.iter(wq(kind + "Reference"))
                    )
            # OUT009 text boxes
            for ac in root.iter("{%s}AlternateContent" % MC_NS):
                choice = ac.find("{%s}Choice" % MC_NS)
                fallback = ac.find("{%s}Fallback" % MC_NS)
                if choice is None or fallback is None:
                    continue
                c_txt = _box_text(choice)
                f_txt = _box_text(fallback)
                if c_txt is None or f_txt is None:
                    continue
                if c_txt != f_txt:
                    findings.append(_make("OUT009", location=_loc(part)))
            # paragraph text checks
            seen: set[str] = set()
            for idx, p in enumerate(all_paragraphs(root)):
                text = paragraph_text(p)
                covered = _literal_spans(text, literals)
                for m in _LEFTOVER.finditer(text):
                    key = m.group(0)
                    if _inside(m.span(), covered):
                        continue
                    if key not in seen:
                        seen.add(key)
                        leftovers.append((key, _loc(part, idx, excerpt=text[:80])))
                for m in _FULLWIDTH.finditer(text):
                    key = m.group(0)
                    if _inside(m.span(), covered):
                        continue
                    if key not in seen:
                        seen.add(key)
                        leftovers.append((key, _loc(part, idx, excerpt=text[:80])))
                if stem == "comments":
                    continue
                for m in _SCAFFOLD.finditer(text):
                    key = m.group(0)
                    if key not in seen:
                        seen.add(key)
                        scaffold.append((key, _loc(part, idx, excerpt=text[:80])))
                if _is_residue(p):
                    residue += 1
                    if residue_first is None:
                        residue_first = _loc(part, idx)

        if core is not None:
            for el in core:
                text = el.text or ""
                covered = _literal_spans(text, literals)
                for m in list(_LEFTOVER.finditer(text)) + list(
                    _FULLWIDTH.finditer(text)
                ):
                    if _inside(m.span(), covered):
                        continue
                    leftovers.append(
                        (
                            m.group(0),
                            _loc("docProps/core.xml", path="core:" + local(el.tag)),
                        )
                    )

        for kind, values in note_refs.items():
            for value, count in sorted(_dupes([v for v in values if v]).items()):
                findings.append(
                    _make(
                        "OUT005",
                        subject=kind + " reference",
                        kind=kind + " reference",
                        id=value,
                        count=count,
                    )
                )

        # A note reference whose note is gone (OUT006, kind "footnote
        # reference" / "endnote reference")
        for kind in ("footnote", "endnote"):
            part = "word/%ss.xml" % kind
            have = (
                {n.get(wq("id")) for n in roots[part] if n.tag == wq(kind)}
                if part in roots
                else set()
            )
            refs = []
            for name, root in roots.items():
                if name not in ("word/footnotes.xml", "word/endnotes.xml"):
                    refs += [
                        (name, el.get(wq("id")))
                        for el in root.iter(wq(kind + "Reference"))
                    ]
            for name, rid in refs:
                if rid not in have:
                    f = _make(
                        "OUT006",
                        location=_loc(name),
                        subject=kind + " reference",
                        kind=kind + " reference",
                        id=rid,
                    )
                    f.message = "A %s reference points to %s %s, which is gone." % (
                        kind,
                        kind,
                        rid,
                    )
                    findings.append(f)

        # OUT007 sections
        doc = roots.get("word/document.xml")
        if doc is not None:
            found = _sections(doc)
            if expected_sections is not None and found != expected_sections:
                findings.append(
                    _make(
                        "OUT007",
                        location=_loc("word/document.xml"),
                        found=found,
                        expected=expected_sections,
                    )
                )

    for text, loc in leftovers:
        findings.append(_make("OUT001", location=loc, text=text))
    if residue:
        findings.append(_make("OUT002", location=residue_first, count=residue))
    for text, loc in scaffold:
        findings.append(_make("OUT008", location=loc, text=text))
    return findings


def _literal_spans(text: str, literals: list[str]) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for value in literals:
        start = text.find(value)
        while start != -1:
            spans.append((start, start + len(value)))
            start = text.find(value, start + 1)
    return spans


def _inside(span: tuple[int, int], covered: list[tuple[int, int]]) -> bool:
    return any(s <= span[0] and span[1] <= e for s, e in covered)


def _box_text(el: ET.Element) -> str | None:
    boxes = list(el.iter(wq("txbxContent")))
    if not boxes:
        return None
    lines = []
    for box in boxes:
        for p in box.iter(wq("p")):
            lines.append(paragraph_text(p))
    return "\n".join(lines)


# =============================================================================
# Paragraph facts (stdlib)
# =============================================================================

R_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


class _Walk:
    def __init__(self) -> None:
        self.text: list[str] = []
        self.pos = 0
        self.anchors: list[dict[str, object]] = []
        self.fields: list[dict[str, object]] = []
        self.results: list[list[int]] = []
        self.hidden: list[list[int]] = []
        self.stack: list[dict] = []  # complex fields
        self.in_cc = False
        self.bound = False

    def add(self, s: str, hidden: bool) -> None:
        if not s:
            return
        start = self.pos
        self.text.append(s)
        self.pos += len(s)
        if hidden:
            if self.hidden and self.hidden[-1][1] == start:
                self.hidden[-1][1] = self.pos
            else:
                self.hidden.append([start, self.pos])

    def field_done(self, instr: str, start: int, end: int) -> None:
        words = instr.split()
        ftype = words[0].upper() if words else ""
        entry: dict[str, object] = {
            "type": ftype,
            "span": [start, end],
            "instr": instr.strip(),
        }
        if ftype in XREF_FIELDS and len(words) > 1:
            entry["target"] = words[1]
        if ftype == "DOCPROPERTY" and len(words) > 1:
            entry["target"] = words[1].strip('"')
        self.fields.append(entry)
        self.results.append([start, end])


def _vanish(run: ET.Element) -> bool:
    rpr = run.find(wq("rPr"))
    if rpr is None:
        return False
    v = rpr.find(wq("vanish"))
    return v is not None and v.get(wq("val"), "true") not in ("0", "false", "off")


def _walk(el: ET.Element, w: _Walk, hidden: bool) -> None:
    for child in el:
        t = child.tag
        lt = local(t)
        if t in (
            wq("del"),
            wq("moveFrom"),
            wq("pPr"),
            wq("rPr"),
            "{%s}Fallback" % MC_NS,
        ):
            continue
        if t == wq("txbxContent"):
            continue  # its paragraphs are facts of their own
        if t == wq("r"):
            _walk(child, w, _vanish(child))
        elif t == wq("t"):
            w.add(child.text or "", hidden)
        elif t == wq("tab"):
            w.add("\t", hidden)
        elif t in (wq("br"), wq("cr")):
            w.add("\n", hidden)
        elif t == wq("noBreakHyphen"):
            w.add("-", hidden)
        elif t == wq("bookmarkStart"):
            w.anchors.append(
                {
                    "kind": "bookmark",
                    "id": child.get(wq("id")),
                    "name": child.get(wq("name")),
                    "pos": w.pos,
                }
            )
        elif t == wq("bookmarkEnd"):
            w.anchors.append(
                {
                    "kind": "bookmark",
                    "id": child.get(wq("id")),
                    "end": True,
                    "pos": w.pos,
                }
            )
        elif t == wq("commentRangeStart"):
            w.anchors.append(
                {
                    "kind": "comment",
                    "id": child.get(wq("id")),
                    "role": "start",
                    "pos": w.pos,
                }
            )
        elif t == wq("commentRangeEnd"):
            w.anchors.append(
                {
                    "kind": "comment",
                    "id": child.get(wq("id")),
                    "role": "end",
                    "pos": w.pos,
                }
            )
        elif t == wq("footnoteReference"):
            w.anchors.append(
                {"kind": "footnote_ref", "id": child.get(wq("id")), "pos": w.pos}
            )
        elif t == wq("fldChar"):
            kind = child.get(wq("fldCharType"))
            if kind == "begin":
                w.stack.append({"instr": "", "start": None})
            elif kind == "separate" and w.stack:
                w.stack[-1]["start"] = w.pos
            elif kind == "end" and w.stack:
                f = w.stack.pop()
                start = f["start"] if f["start"] is not None else w.pos
                w.field_done(f["instr"], start, w.pos)
        elif t == wq("instrText"):
            if w.stack:
                w.stack[-1]["instr"] += child.text or ""
        elif t == wq("fldSimple"):
            start = w.pos
            _walk(child, w, hidden)
            w.field_done(child.get(wq("instr"), ""), start, w.pos)
        elif t == wq("sdt"):
            w.in_cc = True
            pr = child.find(wq("sdtPr"))
            if pr is not None and pr.find(wq("dataBinding")) is not None:
                w.bound = True
            _walk(child, w, hidden)
        elif lt in ("instrText", "delText"):
            continue
        else:
            _walk(child, w, hidden)


def paragraph_facts(
    xml: bytes, part: str = "word/document.xml"
) -> list[ParagraphFacts]:
    """One :class:`ParagraphFacts` per ``w:p`` of the part, in document order
    (DESIGN.md §4.2 indexing), gathered with ElementTree before any tag join.
    Offsets (``anchors[].pos``, spans) are character offsets in ``raw_text``."""
    root = parse(xml)
    stem = part.rsplit("/", 1)[-1].removesuffix(".xml")
    parent: dict[int, ET.Element] = {}
    for el in root.iter():
        for child in el:
            parent[id(child)] = el
    tpaths = _table_paths(root)
    row_counts = {id(tbl): len(_rows(tbl)) for tbl in root.iter(wq("tbl"))}
    seg: dict[int, str] = {}
    for i, tbl in enumerate(root.iter(wq("tbl"))):
        seg[id(tbl)] = "tbl%d" % i
        for j, tr in enumerate(_rows(tbl)):
            seg[id(tr)] = "tr%d" % j
            for k, tc in enumerate(_cells(tr)):
                seg[id(tc)] = "tc%d" % k
    for i, box in enumerate(root.iter(wq("txbxContent"))):
        seg[id(box)] = "txbx%d" % i
    for i, sdt in enumerate(root.iter(wq("sdt"))):
        seg[id(sdt)] = "sdt%d" % i
    out: list[ParagraphFacts] = []
    for index, p in enumerate(all_paragraphs(root)):
        w = _Walk()
        _walk(p, w, False)
        raw = "".join(w.text)
        cell = None
        cell_paras = 0
        rows = 0
        in_box = False
        in_cc = w.in_cc
        bound = w.bound
        anc = parent.get(id(p))
        segments: list[str] = []
        while anc is not None:
            if id(anc) in seg:
                segments.append(seg[id(anc)])
            if anc.tag == wq("tc") and cell is None:
                cell = tpaths.get(id(anc))
                cell_paras = sum(1 for b in _block_children(anc) if b.tag == wq("p"))
            elif anc.tag == wq("tbl") and rows == 0 and cell is not None:
                rows = row_counts.get(id(anc), 0)
            elif anc.tag == wq("txbxContent"):
                in_box = True
            elif anc.tag == wq("sdt"):
                in_cc = True
                pr = anc.find(wq("sdtPr"))
                if pr is not None and pr.find(wq("dataBinding")) is not None:
                    bound = True
            anc = parent.get(id(anc))
        ppr = p.find(wq("pPr"))
        style = None
        has_sect = numbered = False
        if ppr is not None:
            st = ppr.find(wq("pStyle"))
            style = st.get(wq("val")) if st is not None else None
            has_sect = ppr.find(wq("sectPr")) is not None
            numbered = ppr.find(wq("numPr")) is not None
        path = "/".join([stem] + segments[::-1])
        out.append(
            ParagraphFacts(
                index=index,
                path="%s/p%d" % (path, index),
                raw_text=raw,
                style=style,
                cell=cell,
                cell_paragraphs=cell_paras,
                row_count=rows,
                has_sectpr=has_sect,
                numbered=numbered,
                in_textbox=in_box,
                in_field_result=w.results,
                in_content_control=in_cc,
                data_bound=bound,
                hidden_spans=w.hidden,
                fields=w.fields,
                anchors=w.anchors,
            )
        )
    return out


# =============================================================================
# Compile-time lint
# =============================================================================


class _Region:
    __slots__ = ("kind", "block", "start", "end", "start_pos", "end_pos", "tag")

    def __init__(self, kind, block, start, end, start_pos, end_pos, tag="") -> None:
        self.tag = tag
        self.kind = kind  # "if" | "for"
        self.block = block  # "p" | "tr" | "tc" | "r" | "inline"
        self.start = start
        self.end = end
        self.start_pos = start_pos
        self.end_pos = end_pos

    def paragraphs(self) -> range:
        """Paragraph indexes that the block can remove or repeat whole."""
        if self.block in ("p", "tr", "tc"):
            return range(self.start, self.end + 1)
        return range(self.start + 1, self.end)

    def covers(self, index: int, pos: int) -> bool:
        if index in self.paragraphs():
            return True
        if self.block in ("p", "tr", "tc"):
            return False
        if self.start == self.end == index:
            return self.start_pos < pos < self.end_pos
        if index == self.start:
            return pos > self.start_pos
        if index == self.end:
            return pos < self.end_pos
        return False

    @property
    def list_name(self) -> str | None:
        m = re.search(r"\bfor\s+[\w, ]+?\s+in\s+([\w.]+)", self.tag)
        return m.group(1) if m else None

    def data(self) -> dict:
        d = {"block_kind": self.kind, "block": self.block}
        if self.kind == "for":
            d["list"] = self.list_name
        return d


def _regions(paragraphs: list[ParagraphFacts]) -> list[_Region]:
    regions: list[_Region] = []
    stack: list[tuple[str, str, int, int, str]] = []
    for f in paragraphs:
        for m in _BLOCK_TAG.finditer(f.raw_text):
            prefix, word = m.group(1), m.group(2)
            if word in ("if", "for"):
                close = f.raw_text.find("%}", m.end())
                tag = f.raw_text[
                    m.start() : close + 2 if close >= 0 else len(f.raw_text)
                ]
                stack.append((word, prefix or "inline", f.index, m.start(), tag))
            elif word in ("endif", "endfor") and stack:
                kind, block, start, spos, tag = stack.pop()
                end = f.raw_text.find("%}", m.end())
                regions.append(
                    _Region(
                        kind,
                        block,
                        start,
                        f.index,
                        spos,
                        end + 2 if end >= 0 else m.end(),
                        tag,
                    )
                )
    return regions


def _table_of(cell: str | None) -> tuple[str, int] | None:
    if not cell:
        return None
    m = re.match(r"^(.*)/tr(\d+)/tc\d+$", cell)
    if not m:
        return None
    return m.group(1), int(m.group(2))


def _tag_spans(text: str) -> list[tuple[int, int]]:
    return [(m.start(), m.end()) for m in TAG_RE.finditer(text)]


def _has_tag(text: str) -> bool:
    return bool(_TAG_OPEN.search(text))


def _overlaps(a: list[int] | tuple[int, int], b: tuple[int, int]) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def _lookalikes(text: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for m in _FULLWIDTH.finditer(text):
        found.append((m.group(0), "full-width braces"))
    for m in _FULLWIDTH_PCT.finditer(text):
        found.append((m.group(0), "a full-width percent sign"))
    for m in _ZERO_WIDTH.finditer(text):
        found.append((m.group(0), "an invisible zero-width character inside the tag"))
    for m in re.finditer(r"\{ +\{|\} +\}|\{ +%|% +\}", text):
        found.append((m.group(0), "a space inside the braces"))
    for m in TAG_RE.finditer(text):
        code = _STRING_LIT.sub("''", m.group(0))
        if "–" in code or "—" in code:
            found.append(
                (m.group(0), "an en or em dash inside a tag, typed by AutoFormat")
            )
    for m in re.finditer(r"\{%[–—]|[–—]%\}", TAG_RE.sub("", text)):
        found.append((m.group(0), "an en or em dash inside a tag, typed by AutoFormat"))
    # Unbalanced: an opening with no closing in the same paragraph.
    rest = TAG_RE.sub(lambda m: " " * len(m.group(0)), text)
    for m in re.finditer(r"\{\{[^}]*\}?(?!\})|\{%[^%]*$", rest):
        frag = m.group(0)
        if frag.endswith("}}"):
            continue
        why = "an unclosed `{{`" if frag.startswith("{{") else "an unclosed `{%`"
        if frag.startswith("{{") and frag.endswith("}"):
            why = "`{{` closed by a single `}`"
        found.append((frag.strip()[:60], why))
    return found


def lint_structure(
    source: TemplateSource,
    tree: list[TreeNode],
    *,
    min_items: dict[str, int] | None = None,
) -> list[Finding]:
    """DOC001-DOC020 from ParagraphFacts + the compiled tree (which paragraphs
    lie inside which condition/loop, by paragraph index).

    ``min_items`` (list field -> its minimum, a required list's default being
    1) lets DOC007/DOC008 skip a loop that cannot be empty. Without it every
    loop is taken as possibly empty, and the findings carry what the caller
    needs to drop them: ``block_kind`` and ``list`` for one block, and for a
    table covered by several row blocks ``blocks`` (one ``{block_kind,
    list}`` each). The finding stands only if *every* block can be empty: an
    ``if`` can; a ``for`` over a list whose minimum is 0 can."""
    findings: list[Finding] = []

    def can_be_empty(d: dict) -> bool:
        if d.get("block_kind") != "for" or min_items is None:
            return True
        return int(min_items.get(str(d.get("list")), 0)) < 1

    del tree  # ranges come from raw_text (module docstring)

    if source.comments:
        findings.append(_make("DOC003", location=_loc("word/comments.xml")))
    if source.tracked_changes:
        findings.append(
            _make(
                "DOC004",
                location=_loc("word/document.xml"),
                kinds=", ".join(sorted(set(source.tracked_changes))),
            )
        )
    if source.external_template:
        findings.append(
            _make(
                "DOC016",
                location=_loc("word/settings.xml"),
                target=source.external_template,
            )
        )

    has_xref = False
    numbered_in_condition = False
    typed_refs: list[tuple[str, SourceLocation]] = []

    for part in source.parts:
        facts = part.paragraphs

        def loc(f: ParagraphFacts, span=None, _part=part) -> SourceLocation:
            return SourceLocation(
                part=_part.part,
                story=_part.story,
                paragraph=f.index,
                path=f.path,
                span=list(span) if span else None,
                excerpt=f.raw_text[:80],
            )

        if part.story is Story.DOCPROPS:
            for f in facts:
                name = f.path
                canon = CORE_ALIASES.get(name, name)
                if _has_tag(f.raw_text):
                    if name not in RENDERED_PROPERTIES:
                        findings.append(
                            _make(
                                "DOC020",
                                location=loc(f),
                                object="the document property %s" % name,
                            )
                        )
                elif f.raw_text.strip() and canon in _DOC021_ITEMS:
                    findings.append(
                        _make("DOC021", location=loc(f), item=name, value=f.raw_text)
                    )
            continue

        for f in facts:
            text = f.raw_text
            for frag, why in _lookalikes(text):
                findings.append(_make("DOC005", location=loc(f), text=frag, why=why))
            tagged = _has_tag(text)
            if tagged and part.story is Story.ENDNOTES:
                findings.append(_make("DOC001", location=loc(f)))
            if tagged and part.story is Story.COMMENTS:
                findings.append(_make("DOC002", location=loc(f)))
            if part.story is Story.OTHER and tagged:
                findings.append(
                    _make(
                        "DOC020",
                        location=loc(f),
                        object="%s (%s)" % (part.part, f.path),
                    )
                )
            if not part.rendered:
                continue
            spans = _tag_spans(text)
            for a in f.anchors:
                pos = int(a.get("pos", -1))
                if any(s < pos < e for s, e in spans):
                    findings.append(
                        _make(
                            "DOC006",
                            location=loc(f),
                            subject=str(a.get("name") or a.get("id")),
                            kind=a.get("kind", "bookmark"),
                        )
                    )
            for rs in f.in_field_result:
                for s in spans:
                    if _overlaps(rs, s):
                        ftype = next(
                            (
                                str(fd.get("type"))
                                for fd in f.fields
                                if fd.get("span") and _overlaps(fd["span"], s)
                            ),
                            "a",
                        )
                        findings.append(
                            _make("DOC013", location=loc(f, s), field=ftype)
                        )
                        break
            if tagged and f.in_textbox:
                findings.append(_make("DOC014", location=loc(f)))
            if tagged and f.data_bound:
                findings.append(_make("DOC015", location=loc(f)))
            for hs in f.hidden_spans:
                hidden = text[hs[0] : hs[1]]
                if hidden.strip():
                    findings.append(
                        _make("DOC017", location=loc(f, hs), text=hidden[:80])
                    )
            for fd in f.fields:
                ftype = str(fd.get("type", ""))
                if ftype in DATE_FIELDS:
                    findings.append(_make("DOC018", location=loc(f), field=ftype))
                if ftype in XREF_FIELDS or ftype == "TOC":
                    has_xref = True
            for m in _TYPED_XREF.finditer(text):
                typed_refs.append((m.group(0), loc(f, (m.start(), m.end()))))

        if not part.rendered:
            continue

        regions = _regions(facts)
        by_index = {f.index: f for f in facts}
        bookmarks: dict[str, tuple[int, int]] = {}
        for f in facts:
            for a in f.anchors:
                if a.get("kind") == "bookmark" and a.get("name") and not a.get("end"):
                    bookmarks.setdefault(
                        str(a["name"]), (f.index, int(a.get("pos", 0)))
                    )

        for r in regions:
            first, last = by_index.get(r.start), by_index.get(r.end)
            if first is None or last is None:
                continue
            # DOC007: {%p %} over every paragraph of one cell
            if r.block == "p" and first.cell and first.cell == last.cell:
                inside = sum(
                    1 for i in r.paragraphs() if by_index[i].cell == first.cell
                )
                if (
                    first.cell_paragraphs
                    and inside >= first.cell_paragraphs
                    and can_be_empty(r.data())
                ):
                    f7 = _make("DOC007", location=loc(first), **r.data())
                    if r.kind == "for":
                        f7.message = (
                            "`{%p for %}` wraps every paragraph of a table cell; an "
                            "empty list leaves a cell with no paragraph."
                        )
                    findings.append(f7)
            # DOC008: {%tr %} over every row
            if r.block == "tr":
                a, b = _table_of(first.cell), _table_of(last.cell)
                if a and b and a[0] == b[0]:
                    rows = first.row_count
                    if a[1] == 0 and b[1] == rows - 1 and can_be_empty(r.data()):
                        f8 = _make(
                            "DOC008", location=loc(first), scope="table", **r.data()
                        )
                        if r.kind == "for":
                            f8.message = (
                                "`{%tr for %}` wraps every row of the table; an empty "
                                "list leaves the table with no rows."
                            )
                        findings.append(f8)
            # {%tc %} over every cell of a row (reported as DOC008, scope row)
            if r.block == "tc" and first.cell and last.cell:
                a, b = _row_of_cell(first.cell), _row_of_cell(last.cell)
                if a and b and a[0] == b[0]:
                    cells = {
                        _row_of_cell(x.cell)[1]
                        for x in facts
                        if x.cell and _row_of_cell(x.cell)[0] == a[0]
                    }
                    if (
                        a[1] == min(cells)
                        and b[1] == max(cells)
                        and can_be_empty(r.data())
                    ):
                        f8 = _make(
                            "DOC008", location=loc(first), scope="row", **r.data()
                        )
                        f8.message = (
                            "`{%tc %}` wraps every cell of a row; the row can end up "
                            "with no cell."
                        )
                        findings.append(f8)
            # DOC009: section break in removable/repeatable paragraphs
            for i in r.paragraphs():
                f = by_index.get(i)
                if f is not None and f.has_sectpr:
                    findings.append(_make("DOC009", location=loc(f)))
                if f is not None and f.numbered and r.kind == "if":
                    numbered_in_condition = True
            # DOC010: anchors in loops
            if r.kind == "for":
                seen: set[tuple[int, str]] = set()
                for i in range(r.start, r.end + 1):
                    f = by_index.get(i)
                    if f is None:
                        continue
                    for a in f.anchors:
                        if r.covers(i, int(a.get("pos", 0))):
                            key = (i, str(a.get("kind")))
                            if key in seen:
                                continue
                            seen.add(key)
                            findings.append(
                                _make(
                                    "DOC010",
                                    location=loc(f),
                                    subject=str(a.get("name") or a.get("id")),
                                    kind=_anchor_word(str(a.get("kind"))),
                                )
                            )
        findings.extend(_doc022(facts, loc, _package_paragraphs(source, part.part)))
        note_of: dict[int, int] = {}
        if part.story in (Story.FOOTNOTES, Story.ENDNOTES):
            for n, group in enumerate(_note_groups(source, part, facts)):
                for i in group:
                    note_of[i] = n
        for r in regions:
            fa, fb = by_index.get(r.start), by_index.get(r.end)
            if fa is not None and fb is not None:
                d25 = _doc025(r, fa, fb, loc, note_of)
                if d25 is not None:
                    findings.append(d25)
        for f8 in _doc008_together(regions, by_index, loc):
            if all(can_be_empty(b) for b in f8.data["blocks"]):
                findings.append(f8)
        findings.extend(_doc023(source, part, facts, regions, loc))
        findings.extend(_doc024(facts, regions, loc))
        # DOC011: REF into optional or repeated text
        for f in facts:
            for fd in f.fields:
                if fd.get("type") not in XREF_FIELDS or not fd.get("target"):
                    continue
                target = str(fd["target"])
                where = bookmarks.get(target)
                if where is None:
                    continue
                if any(r.covers(where[0], where[1]) for r in regions):
                    findings.append(
                        _make(
                            "DOC011",
                            location=loc(f),
                            subject=target,
                            field=fd.get("type"),
                            target=target,
                        )
                    )

    findings.extend(_package_metadata(source))
    if numbered_in_condition:
        for text, l in typed_refs:
            findings.append(_make("DOC012", location=l, text=text))
    if has_xref:
        findings.append(_make("DOC019", location=_loc("word/document.xml")))
    return findings


def _row_of_cell(cell: str) -> tuple[str, int] | None:
    m = re.match(r"^(.*/tr\d+)/tc(\d+)$", cell)
    return (m.group(1), int(m.group(2))) if m else None


def _container(path: str) -> str:
    return re.sub(r"/p\d+$", "", path or "")


def _scope_text(facts, f, prefix: str) -> tuple[str, list]:
    """The paragraphs of the paragraph / row / cell holding a block tag,
    nested tables included (by structural path)."""
    box = _container(f.path)
    if prefix == "p" or not re.search(r"/tc\d+$", box):
        return "paragraph", [f]
    if prefix == "tc":
        return "cell", [x for x in facts if (x.path or "").startswith(box + "/")]
    row = re.sub(r"/tc\d+$", "", box)
    return "row", [x for x in facts if (x.path or "").startswith(row + "/")]


#: Content a block-tag paragraph may not hold besides the tag (deleted with it).
_NON_TEXT = {
    "drawing": "a picture",
    "pict": "a picture",
    "object": "an embedded object",
    "footnoteReference": "a footnote reference",
    "endnoteReference": "an endnote reference",
    "fldChar": "a field",
    "fldSimple": "a field",
    "oMath": "an equation",
}


def _non_text(f, xml_paras) -> str | None:
    if xml_paras is not None and f.index < len(xml_paras):
        for el in xml_paras[f.index].iter():
            what = _NON_TEXT.get(local(el.tag))
            if what:
                return what
        return None
    for a in f.anchors:
        if a.get("kind") in ("footnote_ref", "endnote_ref"):
            return "a %s reference" % str(a["kind"]).split("_")[0]
    if f.fields:
        return "a field"
    return None


def _doc022(facts, loc, xml_paras=None) -> list[Finding]:
    """A ``{%p``/``{%tr``/``{%tc`` tag replaces its whole paragraph, row or
    cell: any other text, tag, picture, note reference, field or object there
    is deleted by the renderer."""
    out: list[Finding] = []
    seen: set[tuple] = set()
    for f in facts:
        for m in _BLOCK_TAG.finditer(f.raw_text):
            prefix = m.group(1)
            if prefix not in ("p", "tr", "tc"):
                continue
            close = f.raw_text.find("%}", m.end())
            end = close + 2 if close >= 0 else len(f.raw_text)
            tag = f.raw_text[m.start() : end]
            scope, members = _scope_text(facts, f, prefix)
            rest = []
            other = None
            for x in members:
                text = x.raw_text
                if x is f:
                    text = text[: m.start()] + text[end:]
                rest.append(text)
                other = other or _non_text(x, xml_paras)
            if "".join(rest).strip() or other:
                key = (scope, tuple(x.index for x in members), tag)
                if key in seen:
                    continue
                seen.add(key)
                item = _make("DOC022", location=loc(f), scope=scope, tag=tag)
                if other and not "".join(rest).strip():
                    item.data["content"] = other
                    item.message = (
                        "The %s holding `%s` also holds %s, which the renderer "
                        "deletes." % (scope, tag, other)
                    )
                out.append(item)
    return out


_APP_ITEMS = ("Company", "Manager", "Template", "HyperlinkBase")


def _package_metadata(source) -> list[Finding]:
    """DOC021 for app.xml items and custom properties (read from the package;
    the reader's TemplateSource carries core properties only)."""
    out: list[Finding] = []
    try:
        with zipfile.ZipFile(source.path) as z:
            names = z.namelist()
            app = (
                parse(z.read("docProps/app.xml"))
                if "docProps/app.xml" in names
                else None
            )
            custom = (
                parse(z.read("docProps/custom.xml"))
                if "docProps/custom.xml" in names
                else None
            )
    except (OSError, KeyError, zipfile.BadZipFile, ET.ParseError, TypeError):
        return out
    if app is not None:
        for el in app:
            name = local(el.tag)
            if name in _APP_ITEMS and (el.text or "").strip():
                out.append(
                    _make(
                        "DOC021",
                        location=_loc("docProps/app.xml", path="app:" + name),
                        item="app:" + name,
                        value=el.text.strip(),
                    )
                )
    if custom is not None:
        for el in custom:
            name = el.get("name") or ""
            value = "".join(el.itertext()).strip()
            out.append(
                _make(
                    "DOC021",
                    location=_loc("docProps/custom.xml", path="custom:" + name),
                    item="custom:" + name,
                    value=value,
                )
            )
    return out


def _package_paragraphs(source, part: str):
    """The part's ``w:p`` elements read from the package, or None."""
    try:
        with zipfile.ZipFile(source.path) as z:
            return all_paragraphs(parse(z.read(part)))
    except (OSError, KeyError, zipfile.BadZipFile, ET.ParseError, TypeError):
        return None


def _scope_word(key: str) -> str:
    m = re.match(r"^note(\w+)/(.*)$", key)
    if m:
        return "note %s (%s)" % (m.group(1), _scope_word(m.group(2)))
    if "/" not in key:
        return "the %s level" % ("body" if key == "document" else key)
    last = key.rsplit("/", 1)[1]
    kind = {"tc": "table cell", "txbx": "text box", "sdt": "content control"}.get(
        re.sub(r"\d+$", "", last), last
    )
    return "%s %s" % (kind, key.split("/", 1)[1])


def _doc025(r, first, last, loc, note_of=None) -> Finding | None:
    """Opening and closing tags of a block at different levels. Each footnote
    and endnote is a container of its own (``note_of``: paragraph -> note)."""
    if r.start == r.end:
        return None
    a, b = _container(first.path), _container(last.path)
    if note_of:
        a = "note%s/%s" % (note_of.get(first.index, "?"), a)
        b = "note%s/%s" % (note_of.get(last.index, "?"), b)
    if r.block == "tr":
        a = re.sub(r"/tr\d+/tc\d+$", "", a)
        b = re.sub(r"/tr\d+/tc\d+$", "", b)
    elif r.block == "tc":
        a, b = re.sub(r"/tc\d+$", "", a), re.sub(r"/tc\d+$", "", b)
    if a == b:
        return None
    return _make(
        "DOC025",
        location=loc(first),
        open=r.tag,
        open_scope=_scope_word(a),
        close_scope=_scope_word(b),
        **r.data(),
    )


def _doc008_together(regions, by_index, loc) -> list[Finding]:
    """Row blocks of one table that, together, cover every row."""
    tables: dict[str, list] = {}
    for r in regions:
        if r.block != "tr":
            continue
        first, last = by_index.get(r.start), by_index.get(r.end)
        if first is None or last is None:
            continue
        a, b = _container(first.path), _container(last.path)
        ma = re.search(r"^(.*)/tr(\d+)/tc\d+$", a)
        mb = re.search(r"^(.*)/tr(\d+)/tc\d+$", b)
        if not ma or not mb or ma.group(1) != mb.group(1):
            continue
        tables.setdefault(ma.group(1), []).append(
            (r, int(ma.group(2)), int(mb.group(2)), first)
        )
    out = []
    for key, items in tables.items():
        if len(items) < 2:
            continue
        rows = items[0][3].row_count
        if any(s == 0 and e == rows - 1 for _r, s, e, _f in items):
            continue  # one block covers every row: reported on its own
        covered = set()
        for r, s, e, _f in items:
            covered.update(range(s, e + 1))
        if rows and covered >= set(range(rows)):
            blocks = [r.data() for r, *_ in items]
            item = _make(
                "DOC008",
                location=loc(items[0][3]),
                scope="table",
                block_kind=(
                    "if" if any(b["block_kind"] == "if" for b in blocks) else "for"
                ),
                blocks=blocks,
            )
            item.message = (
                "The row blocks of this table together wrap every row; when all "
                "of them are empty the table has no rows."
            )
            out.append(item)
    return out


def _note_groups(source, part, facts) -> list[list[int]]:
    """Paragraph indexes per footnote/endnote (from the package when it can
    be read; else the whole part as one group)."""
    try:
        with zipfile.ZipFile(source.path) as z:
            root = parse(z.read(part.part))
    except (OSError, KeyError, zipfile.BadZipFile, ET.ParseError):
        return [[f.index for f in facts]]
    index = {id(p): i for i, p in enumerate(all_paragraphs(root))}
    groups = []
    for note in root:
        if note.tag not in (wq("footnote"), wq("endnote")):
            continue
        if note.get(wq("type")) in (
            "separator",
            "continuationSeparator",
            "continuationNotice",
        ):
            continue
        groups.append([index[id(p)] for p in note.iter(wq("p"))])
    return groups


def _doc023(source, part, facts, regions, loc) -> list[Finding]:
    story = part.story
    if story not in (Story.HEADER, Story.FOOTER, Story.FOOTNOTES):
        return []
    covered: set[int] = set()
    for r in regions:
        if r.block in ("p", "tr", "tc"):
            covered.update(r.paragraphs())
    if not covered:
        return []
    if story is Story.FOOTNOTES:
        groups = _note_groups(source, part, facts)
        word = "footnote"
    else:
        groups = [[f.index for f in facts]]
        word = story.value
    by_index = {f.index: f for f in facts}
    out = []
    for g in groups:
        if g and all(i in covered for i in g) and g[0] in by_index:
            out.append(_make("DOC023", location=loc(by_index[g[0]]), story=word))
    return out


def _doc024(facts, regions, loc) -> list[Finding]:
    """A range whose start and end fall on different sides of a block, and a
    range with only one end in the template."""
    marks: dict[tuple[str, str], dict[str, tuple]] = {}
    for f in facts:
        for a in f.anchors:
            kind = str(a.get("kind"))
            if kind not in ("bookmark", "comment"):
                continue
            role = "end" if a.get("end") or a.get("role") == "end" else "start"
            if a.get("role") == "reference":
                continue
            key = (kind, str(a.get("id")))
            marks.setdefault(key, {})[role] = (f, int(a.get("pos", 0)), a.get("name"))
    out = []
    for (kind, rid), sides in sorted(marks.items()):
        word = "bookmark" if kind == "bookmark" else "comment range"
        if len(sides) == 1:
            role, (f, _pos, name) = next(iter(sides.items()))
            other = "start" if role == "end" else "end"
            item = _make("DOC024", location=loc(f), kind=word, name=name or rid, id=rid)
            item.message = (
                "The %s %s %s has no %s in the template; every render would carry an orphan marker."
                % (
                    word,
                    name or rid,
                    role,
                    other,
                )
            )
            out.append(item)
            continue
        fs, ps, name = sides["start"]
        fe, pe, _ = sides["end"]
        for r in regions:
            if r.covers(fs.index, ps) != r.covers(fe.index, pe):
                out.append(
                    _make(
                        "DOC024",
                        location=loc(fs),
                        kind=word,
                        name=name or rid,
                        id=rid,
                        **r.data(),
                    )
                )
                break
    return out


def _anchor_word(kind: str) -> str:
    return {
        "bookmark": "bookmark",
        "comment": "comment anchor",
        "footnote_ref": "footnote reference",
    }.get(kind, kind)
