"""S1 extract: paragraph model with stable ids and signals (AUT-3). Owner: WP-G.

Uses ``word.ox`` to read runs (merging fragmented runs into RunSpans by
formatting signature, rsids/proofErr ignored), numbering, fields, bookmarks,
comments, highlights, hidden text; then ``authoring.brackets`` and the other
signal detectors.

As built (for packages H, I, J):

* Paragraph ids are ``<source_id>/<story>/<index:04d>``. ``<story>`` is
  ``body`` for ``word/document.xml``, ``footnotes`` / ``endnotes`` for those
  parts, and the part's file stem for headers and footers (``header1``,
  ``footer2``), so ids stay unique when a package has several header parts.
  ``index`` is the 0-based position of the ``w:p`` in ``root.iter(w:p)`` of
  that part (nested tables and both copies of text-box content count): the
  same index as ``SourceLocation.paragraph`` and the census.
* ``Paragraph.text`` is the base view (tracked insertions rejected, deletions
  kept; field instructions dropped, field results kept; nested text-box
  paragraphs excluded; ``w:tab`` -> ``\\t``, ``w:br``/``w:cr`` -> ``\\n``,
  ``w:noBreakHyphen`` -> ``-``). It is never trimmed: spans index into it.
* ``runs`` tile ``[0, len(text))``; ``fmt`` is ``""`` for a run without
  properties, else the first 12 hex characters of the sha256 of the canonical
  ``w:rPr`` (rsid attributes removed). Adjacent runs with equal ``fmt`` merge.
* ``barriers``: ``{"kind": "field", "field": "REF", "instr": ..., "span": [a, b]}``
  (field results), ``{"kind": "bookmark", "name", "span"}`` (``_GoBack``
  ignored; ``_Ref*`` included), ``{"kind": "comment", "id", "span"}``,
  ``{"kind": "content_control", "tag", "span"}``. Ranges that cross paragraphs
  are cut per paragraph.
* ``signals`` (sorted by span): ``bracket`` and ``underscore_blank`` and
  ``drafting_note`` (``brackets.classify``), ``words_figures``, ``highlight``
  (``detail.color``), ``comment`` (``detail {id, text}``; authors are left
  out), ``defined_term`` (``detail.term``; span covers the quoted term),
  ``xref_field`` (``detail {field, instr, target}``), ``merge_field``,
  ``footnote`` (zero-width, ``detail {id, kind}``), ``execution_block``.
  Every signal's ``text == paragraph.text[span[0]:span[1]]``.
* ``numbering``: ``{"num_id", "ilvl", "label", "format", "source": direct|style}``
  with the automatic number computed from ``numbering.xml``.
* The source copy is opened read-only and never written.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from coquill_engine.schema.authoring import (
    Paragraph,
    ParagraphModel,
    RunSpan,
    Signal,
)

EXTRACT_VERSION = "1"

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"


def _w(local: str) -> str:
    return "{%s}%s" % (W, local)


def _local(tag: Any) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


_SKIP = {
    _w("pPr"),
    _w("rPr"),
    _w("sectPr"),
    _w("tblPr"),
    _w("trPr"),
    _w("tcPr"),
    _w("tblGrid"),
    _w("sdtPr"),
    _w("sdtEndPr"),
    _w("tblPrEx"),
    _w("ins"),  # base view: insertions rejected
    _w("moveTo"),
    _w("commentReference"),
    _w("proofErr"),
    _w("lastRenderedPageBreak"),
    _w("softHyphen"),
}
_XREF_FIELDS = {"REF", "PAGEREF", "NOTEREF"}


def story_token(part: str) -> str:
    if part == "word/document.xml":
        return "body"
    stem = part[len("word/") : -len(".xml")]
    return stem


def paragraph_id(source_id: str, part: str, index: int) -> str:
    return f"{source_id}/{story_token(part)}/{index:04d}"


# --- canonical formatting signature ------------------------------------------


def _canon(el: Any) -> str:
    if el is None:
        return ""
    attrs = sorted(
        (_local(k), v) for k, v in el.attrib.items() if "rsid" not in _local(k).lower()
    )
    inner = "".join(_canon(c) for c in el if isinstance(c.tag, str))
    return "<%s%s>%s</>" % (
        _local(el.tag),
        "".join(' %s="%s"' % kv for kv in attrs),
        inner,
    )


def _fmt(rpr: Any) -> str:
    if rpr is None or len(rpr) == 0 and not rpr.attrib:
        return ""
    return hashlib.sha256(_canon(rpr).encode("utf-8")).hexdigest()[:12]


# --- numbering ---------------------------------------------------------------


_ROMAN = [
    (1000, "m"),
    (900, "cm"),
    (500, "d"),
    (400, "cd"),
    (100, "c"),
    (90, "xc"),
    (50, "l"),
    (40, "xl"),
    (10, "x"),
    (9, "ix"),
    (5, "v"),
    (4, "iv"),
    (1, "i"),
]


def _roman(n: int) -> str:
    out = ""
    for v, s in _ROMAN:
        while n >= v:
            out += s
            n -= v
    return out


def _letters(n: int) -> str:
    if n <= 0:
        return str(n)
    k = (n - 1) % 26
    return chr(ord("a") + k) * ((n - 1) // 26 + 1)


def _format_number(n: int, fmt: str) -> str:
    if fmt == "lowerLetter":
        return _letters(n)
    if fmt == "upperLetter":
        return _letters(n).upper()
    if fmt == "lowerRoman":
        return _roman(n)
    if fmt == "upperRoman":
        return _roman(n).upper()
    if fmt == "decimalZero":
        return "%02d" % n
    if fmt in ("none",):
        return ""
    return str(n)


class _Numbering:
    def __init__(self, pkg: Any) -> None:
        self.abstract: dict[str, dict[int, tuple[str, str, int]]] = {}
        self.nums: dict[str, tuple[str, dict[int, int]]] = {}
        self.styles: dict[str, tuple[str | None, str | None, int | None]] = {}
        self.counters: dict[str, dict[int, int]] = {}
        if pkg.has("word/numbering.xml"):
            root = pkg.xml("word/numbering.xml")
            for an in root.iter(_w("abstractNum")):
                levels = {}
                for lvl in an.iter(_w("lvl")):
                    ilvl = int(lvl.get(_w("ilvl"), "0"))
                    fmt_el = lvl.find(_w("numFmt"))
                    txt_el = lvl.find(_w("lvlText"))
                    start_el = lvl.find(_w("start"))
                    levels[ilvl] = (
                        (
                            fmt_el.get(_w("val"), "decimal")
                            if fmt_el is not None
                            else "decimal"
                        ),
                        txt_el.get(_w("val"), "") if txt_el is not None else "",
                        _int(
                            start_el.get(_w("val")) if start_el is not None else None, 1
                        ),
                    )
                self.abstract[an.get(_w("abstractNumId"), "")] = levels
            for num in root.iter(_w("num")):
                ref = num.find(_w("abstractNumId"))
                overrides = {}
                for ov in num.iter(_w("lvlOverride")):
                    so = ov.find(_w("startOverride"))
                    if so is not None:
                        overrides[int(ov.get(_w("ilvl"), "0"))] = _int(
                            so.get(_w("val")), 1
                        )
                self.nums[num.get(_w("numId"), "")] = (
                    ref.get(_w("val"), "") if ref is not None else "",
                    overrides,
                )
        if pkg.has("word/styles.xml"):
            for st in pkg.xml("word/styles.xml").iter(_w("style")):
                sid = st.get(_w("styleId"))
                based = st.find(_w("basedOn"))
                num_id = ilvl = None
                ppr = st.find(_w("pPr"))
                if ppr is not None and ppr.find(_w("numPr")) is not None:
                    npr = ppr.find(_w("numPr"))
                    ni, il = npr.find(_w("numId")), npr.find(_w("ilvl"))
                    num_id = ni.get(_w("val")) if ni is not None else None
                    ilvl = _int(il.get(_w("val")) if il is not None else None, 0)
                self.styles[sid] = (
                    based.get(_w("val")) if based is not None else None,
                    num_id,
                    ilvl,
                )

    def _style_numpr(self, style: str | None) -> tuple[str | None, int | None]:
        seen = set()
        while style and style not in seen:
            seen.add(style)
            based, num_id, ilvl = self.styles.get(style, (None, None, None))
            if num_id is not None:
                return num_id, ilvl
            style = based
        return None, None

    def label(self, ppr: Any, style: str | None) -> dict | None:
        num_id = ilvl = None
        source = "direct"
        npr = ppr.find(_w("numPr")) if ppr is not None else None
        if npr is not None:
            ni, il = npr.find(_w("numId")), npr.find(_w("ilvl"))
            num_id = ni.get(_w("val")) if ni is not None else None
            ilvl = _int(il.get(_w("val")) if il is not None else None, None)
        if num_id is None:
            num_id, s_ilvl = self._style_numpr(style)
            source = "style"
            if ilvl is None:
                ilvl = s_ilvl
        if num_id is None or num_id == "0":
            return None
        ilvl = ilvl or 0
        abs_id, overrides = self.nums.get(num_id, ("", {}))
        levels = self.abstract.get(abs_id, {})
        counters = self.counters.setdefault(abs_id or num_id, {})
        fmt, text, start = levels.get(ilvl, ("decimal", "%%%d." % (ilvl + 1), 1))
        start = overrides.get(ilvl, start)
        counters[ilvl] = counters.get(ilvl, start - 1) + 1
        for deeper in [k for k in counters if k > ilvl]:
            del counters[deeper]

        def repl(m: re.Match) -> str:
            k = int(m.group(1)) - 1
            lf, _t, ls = levels.get(k, ("decimal", "", 1))
            ls = overrides.get(k, ls)
            return _format_number(counters.get(k, ls), lf)

        label = text if fmt == "bullet" else re.sub(r"%(\d)", repl, text)
        return {
            "num_id": num_id,
            "ilvl": ilvl,
            "label": label,
            "format": fmt,
            "source": source,
        }


def _int(v: Any, default: Any) -> Any:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


# --- the walk ----------------------------------------------------------------


class _P:
    def __init__(self, index: int, el: Any, in_textbox: bool, in_fallback: bool):
        self.index = index
        self.el = el
        self.in_textbox = in_textbox
        self.in_fallback = in_fallback
        self.chars: list[str] = []
        self.fmts: list[str] = []
        self.hidden: list[bool] = []
        self.highlight: list[str | None] = []
        self.footnotes: list[dict] = []


class _Walker:
    def __init__(self) -> None:
        self.paras: list[_P] = []
        self.stack: list[_P] = []
        self.run_stack: list[tuple[str, bool, str | None]] = []
        self.fields: list[dict] = []  # open complex fields
        self.done_fields: list[dict] = []
        self.marks: list[dict] = []  # bookmark / comment start-end events
        self.sdts: list[dict] = []
        self.txbx = 0
        self.fallback = 0
        self.sdt_seq = 0

    # position helpers
    def pos(self) -> tuple[int, int] | None:
        if not self.stack:
            return None
        top = self.stack[-1]
        return top.index, len(top.chars)

    def _emit(self, text: str) -> None:
        if not self.stack or not text:
            return
        if self.fields and self.fields[-1]["result"] is None:
            return  # field instruction region
        top = self.stack[-1]
        fmt, hidden, hl = self.run_stack[-1] if self.run_stack else ("", False, None)
        for ch in text:
            top.chars.append(ch)
            top.fmts.append(fmt)
            top.hidden.append(hidden)
            top.highlight.append(hl)

    def walk(self, el: Any) -> None:
        tag = el.tag
        if not isinstance(tag, str) or tag in _SKIP:
            return
        if tag == "{%s}Fallback" % MC:
            self.fallback += 1
            for c in el:
                self.walk(c)
            self.fallback -= 1
            return
        if tag == _w("p"):
            p = _P(len(self.paras), el, self.txbx > 0, self.fallback > 0)
            self.paras.append(p)
            self.stack.append(p)
            for c in el:
                self.walk(c)
            self.stack.pop()
            return
        if tag == _w("txbxContent"):
            self.txbx += 1
            for c in el:
                self.walk(c)
            self.txbx -= 1
            return
        if tag == _w("r"):
            rpr = el.find(_w("rPr"))
            hidden = False
            hl = None
            if rpr is not None:
                v = rpr.find(_w("vanish"))
                hidden = v is not None and v.get(_w("val"), "1") not in (
                    "0",
                    "false",
                    "off",
                )
                h = rpr.find(_w("highlight"))
                if h is not None and h.get(_w("val"), "none") != "none":
                    hl = h.get(_w("val"))
            self.run_stack.append((_fmt(rpr), hidden, hl))
            for c in el:
                self.walk(c)
            self.run_stack.pop()
            return
        if tag in (_w("t"), _w("delText")):
            self._emit(el.text or "")
            return
        if tag == _w("tab"):
            self._emit("\t")
            return
        if tag in (_w("br"), _w("cr")):
            self._emit("\n")
            return
        if tag == _w("noBreakHyphen"):
            self._emit("-")
            return
        if tag == _w("fldChar"):
            kind = el.get(_w("fldCharType"))
            if kind == "begin":
                self.fields.append({"instr": "", "result": None, "start": None})
            elif kind == "separate" and self.fields:
                self.fields[-1]["result"] = True
                self.fields[-1]["start"] = self.pos()
            elif kind == "end" and self.fields:
                f = self.fields.pop()
                f["end"] = self.pos()
                self.done_fields.append(f)
            return
        if tag == _w("instrText"):
            if self.fields and self.fields[-1]["result"] is None:
                self.fields[-1]["instr"] += el.text or ""
            return
        if tag == _w("fldSimple"):
            f = {"instr": el.get(_w("instr"), ""), "result": True, "start": self.pos()}
            self.fields.append(f)
            for c in el:
                self.walk(c)
            self.fields.pop()
            f["end"] = self.pos()
            self.done_fields.append(f)
            return
        if tag in (_w("bookmarkStart"), _w("bookmarkEnd")):
            self.marks.append(
                {
                    "kind": "bookmark",
                    "edge": "start" if tag == _w("bookmarkStart") else "end",
                    "id": el.get(_w("id")),
                    "name": el.get(_w("name")),
                    "pos": self.pos(),
                    "after": len(self.paras),
                }
            )
            return
        if tag in (_w("commentRangeStart"), _w("commentRangeEnd")):
            self.marks.append(
                {
                    "kind": "comment",
                    "edge": "start" if tag == _w("commentRangeStart") else "end",
                    "id": el.get(_w("id")),
                    "pos": self.pos(),
                    "after": len(self.paras),
                }
            )
            return
        if tag in (_w("footnoteReference"), _w("endnoteReference")):
            if self.stack:
                top = self.stack[-1]
                top.footnotes.append(
                    {
                        "id": el.get(_w("id")),
                        "kind": _local(tag)[: -len("Reference")],
                        "at": len(top.chars),
                    }
                )
            return
        if tag == _w("sdt"):
            pr = el.find(_w("sdtPr"))
            tag_el = pr.find(_w("tag")) if pr is not None else None
            alias = pr.find(_w("alias")) if pr is not None else None
            rec = {
                "tag": (tag_el.get(_w("val")) if tag_el is not None else None)
                or (alias.get(_w("val")) if alias is not None else None),
                "start": self.pos(),
                "first_para": len(self.paras),
                "owner": self.stack[-1].index if self.stack else None,
            }
            for c in el:
                self.walk(c)
            rec["end"] = self.pos()
            rec["last_para"] = len(self.paras)
            self.sdts.append(rec)
            return
        for c in el:
            self.walk(c)


# --- structural path (spike 2 form) ------------------------------------------


def _paths(root: Any, part: str) -> dict:
    out: dict = {}
    body = root.find(_w("body"))
    top = body if body is not None else root
    tcount = [0]
    prefix = part.split("/")[-1].replace(".xml", "")

    def walk(container: Any, path: str) -> None:
        pi = 0
        for child in container:
            if child.tag == _w("p"):
                out[child] = "%s/p%d" % (path, pi)
                pi += 1
            elif child.tag == _w("tbl"):
                ti = tcount[0]
                tcount[0] += 1
                for ri, tr in enumerate(child.findall(_w("tr"))):
                    for ci, tc in enumerate(tr.findall(_w("tc"))):
                        walk(tc, "%s/tbl%d/tr%d/tc%d" % (path, ti, ri, ci))
            elif child.tag == _w("sdt"):
                content = child.find(_w("sdtContent"))
                if content is not None:
                    walk(content, "%s/sdt" % path)

    walk(top, prefix)
    return out


# --- detectors ----------------------------------------------------------------

_Q_OPEN = '"“'
_Q_CLOSE = '"”'
_DEF_PAREN = re.compile(
    r"\(\s*(?:together,?\s+|each,?\s+|individually,?\s+|hereinafter,?\s+|"
    r"collectively,?\s+)?(?:(?:the|a|an)\s+)?(?:each\s+(?:a|an)\s+)?"
    r"([\"“]([^\"“”]{1,60})[\"”])"
)
_DEF_MEANS = re.compile(
    r"^\s*(?:\(?[a-z0-9]{1,4}[.)]\s+)?([\"“]([^\"“”]{1,60})[\"”])\s+"
    r"(?:means|shall\s+mean|has\s+the\s+meaning|includes|refers\s+to)\b",
    re.I,
)


def _defined_terms(text: str) -> list[Signal]:
    out = []
    seen = set()
    for rx in (_DEF_PAREN, _DEF_MEANS):
        for m in rx.finditer(text):
            a, b = m.span(1)
            if (a, b) in seen:
                continue
            seen.add((a, b))
            out.append(
                Signal(
                    kind="defined_term",
                    span=[a, b],
                    text=text[a:b],
                    detail={"term": m.group(2).strip()},
                )
            )
    return out


def _spans(flags: list, want=lambda v: bool(v)) -> list[tuple[int, int, Any]]:
    out = []
    i = 0
    while i < len(flags):
        v = flags[i]
        if want(v):
            j = i
            while j < len(flags) and flags[j] == v:
                j += 1
            out.append((i, j, v))
            i = j
        else:
            i += 1
    return out


def _cut(start, end, lengths: list[int]) -> list[tuple[int, list[int]]]:
    """A range from (para, pos) to (para, pos) cut into per-paragraph spans.
    ``None`` ends mean "outside any paragraph" and are resolved by the caller."""
    (pa, a), (pb, b) = start, end
    if pb < pa:
        return []
    if pa == pb:
        return [(pa, [a, max(a, b)])]
    out = [(pa, [a, lengths[pa]])]
    for k in range(pa + 1, pb):
        out.append((k, [0, lengths[k]]))
    out.append((pb, [0, b]))
    return out


def _resolve(mark: dict, lengths: list[int], edge: str) -> tuple[int, int] | None:
    if mark["pos"] is not None:
        return mark["pos"]
    after = mark["after"]  # paragraphs seen before this marker
    if edge == "start":
        return (after, 0) if after < len(lengths) else None
    return (after - 1, lengths[after - 1]) if after > 0 else None


def _comment_texts(pkg: Any) -> dict[str, str]:
    out = {}
    if not pkg.has("word/comments.xml"):
        return out
    for c in pkg.xml("word/comments.xml").iter(_w("comment")):
        texts = []
        for p in c.iter(_w("p")):
            texts.append("".join(t.text or "" for t in p.iter(_w("t"))))
        out[c.get(_w("id"))] = "\n".join(texts).strip()
    return out


def _part_paragraphs(
    pkg: Any,
    part: str,
    source_id: str,
    numbering: _Numbering,
    comments: dict[str, str],
) -> list[Paragraph]:
    from coquill_engine.authoring import brackets
    from coquill_engine.schema.common import SourceLocation
    from coquill_engine.word.parts import story_of

    root = pkg.xml(part)
    walker = _Walker()
    walker.walk(root)
    paths = _paths(root, part)
    lengths = [len(p.chars) for p in walker.paras]
    barriers: list[list[dict]] = [[] for _ in walker.paras]
    extra: list[list[Signal]] = [[] for _ in walker.paras]
    texts = ["".join(p.chars) for p in walker.paras]

    # fields
    for f in walker.done_fields:
        words = f["instr"].split()
        ftype = words[0].upper() if words else ""
        if f.get("start") is None or f.get("end") is None:
            continue
        for k, span in _cut(f["start"], f["end"], lengths):
            barriers[k].append(
                {
                    "kind": "field",
                    "field": ftype,
                    "instr": f["instr"].strip(),
                    "span": span,
                }
            )
            if ftype in _XREF_FIELDS or ftype == "MERGEFIELD":
                kind = "merge_field" if ftype == "MERGEFIELD" else "xref_field"
                extra[k].append(
                    Signal(
                        kind=kind,
                        span=list(span),
                        text=texts[k][span[0] : span[1]],
                        detail={
                            "field": ftype,
                            "instr": f["instr"].strip(),
                            "target": words[1] if len(words) > 1 else None,
                        },
                    )
                )
    # bookmarks and comments
    opened: dict[tuple[str, str], dict] = {}
    for m in walker.marks:
        key = (m["kind"], m["id"])
        if m["edge"] == "start":
            opened[key] = m
            continue
        start = opened.pop(key, None)
        if start is None:
            continue
        a = _resolve(start, lengths, "start")
        b = _resolve(m, lengths, "end")
        if a is None or b is None:
            continue
        if m["kind"] == "bookmark" and (start.get("name") or "") == "_GoBack":
            continue
        for k, span in _cut(a, b, lengths):
            if m["kind"] == "bookmark":
                barriers[k].append(
                    {"kind": "bookmark", "name": start.get("name"), "span": span}
                )
            else:
                barriers[k].append({"kind": "comment", "id": m["id"], "span": span})
                extra[k].append(
                    Signal(
                        kind="comment",
                        span=list(span),
                        text=texts[k][span[0] : span[1]],
                        detail={"id": m["id"], "text": comments.get(m["id"], "")},
                    )
                )
    # content controls
    for s in walker.sdts:
        if s["last_para"] > s["first_para"]:
            for k in range(s["first_para"], s["last_para"]):
                barriers[k].append(
                    {
                        "kind": "content_control",
                        "tag": s["tag"],
                        "span": [0, lengths[k]],
                    }
                )
        elif s["start"] is not None and s["end"] is not None:
            for k, span in _cut(s["start"], s["end"], lengths):
                barriers[k].append(
                    {"kind": "content_control", "tag": s["tag"], "span": span}
                )

    out: list[Paragraph] = []
    for p, text in zip(walker.paras, texts):
        ppr = p.el.find(_w("pPr"))
        style_el = ppr.find(_w("pStyle")) if ppr is not None else None
        style = style_el.get(_w("val")) if style_el is not None else None
        runs = [
            RunSpan(start=a, end=b, fmt=v) for a, b, v in _spans(p.fmts, lambda v: True)
        ]
        hidden = [[a, b] for a, b, _v in _spans(p.hidden)]
        signals: list[Signal] = []
        signals.extend(brackets.classify(text))
        signals.extend(brackets.words_figures(text))
        signals.extend(_defined_terms(text))
        for a, b, color in _spans(p.highlight):
            signals.append(
                Signal(
                    kind="highlight",
                    span=[a, b],
                    text=text[a:b],
                    detail={"color": color},
                )
            )
        for fn in p.footnotes:
            signals.append(
                Signal(
                    kind="footnote",
                    span=[fn["at"], fn["at"]],
                    text="",
                    detail={"id": fn["id"], "kind": fn["kind"]},
                )
            )
        signals.extend(extra[p.index])
        loc = SourceLocation(
            part=part,
            story=story_of(part),
            paragraph=p.index,
            path=paths.get(p.el),
            excerpt=text[:60] or None,
            source_id=source_id,
        )
        out.append(
            Paragraph(
                id=paragraph_id(source_id, part, p.index),
                location=loc,
                text=text,
                style=style,
                numbering=None if p.in_fallback else numbering.label(ppr, style),
                runs=runs,
                barriers=sorted(
                    barriers[p.index],
                    key=lambda b: (b["span"][0], b["span"][1], b["kind"]),
                ),
                signals=signals,
                in_textbox=p.in_textbox,
                hidden_spans=hidden,
            )
        )
    for s in brackets.execution_blocks(out):
        out[s.detail["index"]].signals.append(s)
    for para in out:
        para.signals.sort(key=lambda s: (s.span[0], -s.span[1], s.kind, s.shape or ""))
    return out


def build_model(path: Path, source_id: str, source_sha256: str) -> ParagraphModel:
    """The paragraph model of one .docx (read-only; never writes)."""
    from coquill_engine.word import ox
    from coquill_engine.word.text import story_parts

    pkg = ox.open_package(Path(path))
    numbering = _Numbering(pkg)
    comments = _comment_texts(pkg)
    paragraphs: list[Paragraph] = []
    for part in story_parts(pkg.names()):
        paragraphs.extend(_part_paragraphs(pkg, part, source_id, numbering, comments))
    terms: dict[str, str] = {}
    for para in paragraphs:
        for s in para.signals:
            if s.kind == "defined_term":
                terms.setdefault(s.detail["term"], para.id)
    return ParagraphModel(
        source_id=source_id,
        source_sha256=source_sha256,
        paragraphs=paragraphs,
        defined_terms=terms,
    )


def extract(ws, source_id: str):
    """-> schema.authoring.ParagraphModel, written to extract/<id>.json."""
    from coquill_engine import util
    from coquill_engine.errors import InputRefused, StateConflict
    from coquill_engine.schema._base import dumps

    record = ws.record
    src = next((s for s in record.sources if s.source_id == source_id), None)
    if src is None:
        raise StateConflict(f"no source {source_id} in {record.workspace}")
    if src.refused:
        raise StateConflict(
            f"{source_id} ({src.original_name}) was refused at intake; it is not extracted"
        )
    path = ws.dir / "sources" / f"{source_id}.docx"
    actual = util.sha256_file(path)
    if actual != src.sha256:
        raise InputRefused(
            f"the workspace copy of {source_id} changed since intake "
            f"(sha256 {actual[:12]}…, recorded {src.sha256[:12]}…)",
            hint=f"purge {record.workspace} and run intake again",
        )
    model = build_model(path, source_id, src.sha256)
    out = ws.dir / "extract" / f"{source_id}.json"
    data = dumps(model).encode("utf-8")
    if not out.exists() or out.read_bytes() != data:
        util.atomic_write(out, data)
    return model


__all__ = ["extract", "build_model", "paragraph_id", "story_token", "EXTRACT_VERSION"]
