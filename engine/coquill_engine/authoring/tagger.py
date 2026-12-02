"""S4 tag insertion on a copy (AUT-5). Owner: WP-I.

Character-offset run splitting; tag run copies the literal's formatting when
uniform, else TagRefused (unless format_policy=first_char). Fails closed on
field results, bookmark/comment/other range boundaries, existing tracked
changes, content controls and text-box paragraphs unless both copies are
tagged. Whole-paragraph conditions use ``{%p %}``. Right-to-left within a
paragraph so offsets stay valid.

One engine serves two outputs: :func:`apply_plan` writes the edits directly
(the template), and ``authoring.redline.make_redline`` writes the *same*
edits as tracked changes authored "CoQuill" (the redline). Accepting the
redline therefore gives the template.

Plan addressing (DESIGN.md §12.3): ``paragraph_id`` is
``<source_id>/<story>/<index:04d>``; ``index`` counts every ``w:p`` of the
part in document order. The story token is ``body`` (``word/document.xml``),
the part's file stem for headers, footers and notes (``header1``,
``footer2``, ``footnotes``), or a bare ``header``/``footer`` when the file has
exactly one such part.

Ops (``PlanEntry.op``) and what they do:

* ``wrap_variable``: the literal at ``span`` becomes ``tag``.
* ``remove_alternative`` / ``remove_scaffolding``: the literal at ``span`` is
  deleted; with ``block: p`` the paragraphs from ``paragraph_id`` to
  ``end_paragraph_id`` are deleted whole (their text must be the literal).
* ``insert_control``: ``tag`` inserted at ``span[0]`` (inline), or as a new
  paragraph (``block: p``) or row (``block: tr``) before ``paragraph_id``.
* ``wrap_condition``: inline, ``tag`` at ``span[0]`` and the closing tag at
  ``span[1]``; ``block: p``, new ``{%p if %}`` / ``{%p endif %}`` paragraphs
  around ``paragraph_id`` .. ``end_paragraph_id``; ``block: tr``, rows.
* ``loop_rows``: new ``{%tr for %}`` / ``{%tr endfor %}`` rows around the rows
  holding ``paragraph_id`` .. ``end_paragraph_id``.

Hard rule 1: a ``tag`` may hold only tag syntax and whitespace unless the
entry records ``wording_origin`` (author or model_accepted).
"""

from __future__ import annotations

import copy
import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from coquill_engine.errors import TagRefused

AUTHOR = "CoQuill"
DEFAULT_DATE = "2026-01-01T00:00:00Z"

TRACKED_KINDS = (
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
RANGE_MARKERS = (
    "bookmarkStart",
    "bookmarkEnd",
    "commentRangeStart",
    "commentRangeEnd",
    "moveFromRangeStart",
    "moveFromRangeEnd",
    "moveToRangeStart",
    "moveToRangeEnd",
    "permStart",
    "permEnd",
)
_STORY = re.compile(r"^word/(document|header\d*|footer\d*|footnotes|endnotes)\.xml$")
_TAG_ONLY = re.compile(r"^(?:\s|\{\{.*?\}\}|\{%.*?%\}|\{#.*?#\})*$", re.S)
_SPAN_OPS = ("wrap_variable", "remove_alternative", "remove_scaffolding")
OPS = _SPAN_OPS + ("insert_control", "wrap_condition", "loop_rows")


def _ox():
    from coquill_engine.word import ox

    return ox


def q(name: str) -> str:
    return _ox().q(name)


def ln(el) -> str:
    return el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""


# =============================================================================
# Reading helpers shared with invariant and redline
# =============================================================================


def story_parts(names: list[str]) -> list[str]:
    from coquill_engine.word.text import story_parts as order

    return [n for n in order(names) if _STORY.match(n)]


def paragraphs(root) -> list:
    """Every ``w:p`` in document order (the §12.3 index)."""
    return list(root.iter(q("w:p")))


def resolve_part(paragraph_id: str, names: list[str]) -> tuple[str, int]:
    """``src1/body/0042`` -> (``word/document.xml``, 42)."""
    try:
        _src, story, idx = paragraph_id.rsplit("/", 2)
        index = int(idx)
    except ValueError as exc:
        raise TagRefused(
            "bad paragraph id %r" % paragraph_id,
            details={"paragraph_id": paragraph_id, "reason": "bad paragraph id"},
        ) from exc
    if story == "body":
        return "word/document.xml", index
    cand = "word/%s.xml" % story
    if cand in names:
        return cand, index
    if story in ("header", "footer"):
        matches = sorted(n for n in names if re.match(r"^word/%s\d*\.xml$" % story, n))
        if len(matches) == 1:
            return matches[0], index
    raise TagRefused(
        "%s: no part for story %r" % (paragraph_id, story),
        details={"paragraph_id": paragraph_id, "reason": "unknown story"},
    )


def canon(el) -> str:
    """Canonical string of a property element, rsid attributes removed."""
    if el is None:
        return ""
    e = copy.deepcopy(el)
    for x in e.iter():
        if not isinstance(x.tag, str):
            continue
        for a in list(x.attrib):
            if "rsid" in a.lower():
                del x.attrib[a]
    s = _ox().tostring(e)
    return re.sub(r' xmlns(:\w+)?="[^"]*"', "", s)


@dataclass
class Atom:
    ch: str
    run: Any
    el: Any
    off: int
    rpr: str
    in_field: bool
    change: tuple[str, str | None] | None  # (ins|del, author)


def _enclosing_change(el, stop):
    for a in el.iterancestors():
        if a is stop:
            break
        n = ln(a)
        if n in ("ins", "moveTo"):
            return ("ins", a.get(q("w:author")))
        if n in ("del", "moveFrom"):
            return ("del", a.get(q("w:author")))
    return None


def atoms(
    p,
    include: Callable[[tuple[str, str | None] | None], bool] | None = None,
    markup: bool = False,
) -> list[Atom]:
    """Visible characters of one paragraph. ``include(change)`` decides which
    tracked text counts (default: the base view, insertions rejected).
    Field instructions are skipped; field results kept and flagged.
    Paragraphs nested in text boxes are skipped (they are their own)."""
    if include is None:
        include = base_view
    out: list[Atom] = []
    fld: list[str] = []
    counts: dict[int, int] = {}
    for el in p.iter():
        if el is p or not isinstance(el.tag, str):
            continue
        nested = False
        for a in el.iterancestors():
            if a is p:
                break
            if ln(a) in ("p", "txbxContent"):
                nested = True
                break
        if nested:
            continue
        n = ln(el)
        if n == "fldChar":
            t = el.get(q("w:fldCharType"))
            if t == "begin":
                fld.append("instr")
            elif t == "separate" and fld:
                fld[-1] = "result"
            elif t == "end" and fld:
                fld.pop()
            continue
        if n not in ("t", "delText", "tab", "br", "cr", "noBreakHyphen"):
            continue
        if n == "t" and fld and fld[-1] == "instr":
            continue
        if n == "tab" and ln(el.getparent()) == "tabs":
            continue
        change = _enclosing_change(el, p)
        if not include(change):
            continue
        in_fld = bool(fld) or any(ln(a) == "fldSimple" for a in el.iterancestors())
        txt = (
            (el.text or "")
            if n in ("t", "delText")
            else {"tab": "\t", "noBreakHyphen": "-"}.get(n, "\n")
        )
        run = el.getparent()
        while run is not None and ln(run) != "r":
            run = run.getparent()
        rpr = canon(run.find(q("w:rPr"))) if run is not None else ""
        if markup and change:
            rpr += "|%s:%s" % (change[0].upper(), change[1])
        for ch in txt:
            k = counts.get(id(el), 0)
            counts[id(el)] = k + 1
            out.append(Atom(ch, run, el, k, rpr, in_fld, change))
    return out


def base_view(change) -> bool:
    return change is None or change[0] == "del"


def accepted_view(change) -> bool:
    return change is None or change[0] == "ins"


def all_view(change) -> bool:
    return True


def para_text(p, include=None) -> str:
    return "".join(a.ch for a in atoms(p, include))


def signature(p, include=None, markup: bool = False) -> list[tuple[str, str]]:
    """Per-character formatting, adjacent equal formats merged."""
    sig: list[list[str]] = []
    for a in atoms(p, include, markup):
        if sig and sig[-1][0] == a.rpr:
            sig[-1][1] += a.ch
        else:
            sig.append([a.rpr, a.ch])
    return [tuple(x) for x in sig]


def merge_split_runs(root, lenient: bool = False):
    """Copy of ``root`` with adjacent plain-text runs of equal formatting
    merged (undoes the run splits tagging makes)."""
    root = copy.deepcopy(root)
    if lenient:
        for el in list(root.iter(q("w:proofErr"))):
            el.getparent().remove(el)
        for el in root.iter():
            if isinstance(el.tag, str):
                for a in list(el.attrib):
                    if "rsid" in a.lower():
                        del el.attrib[a]

    def simple(r):
        return ln(r) == "r" and all(c.tag in (q("w:rPr"), q("w:t")) for c in r)

    for parent in list(root.iter()):
        kids = list(parent)
        i = 0
        while i < len(kids) - 1:
            a, b = kids[i], kids[i + 1]
            if (
                simple(a)
                and simple(b)
                and dict(a.attrib) == dict(b.attrib)
                and canon(a.find(q("w:rPr"))) == canon(b.find(q("w:rPr")))
            ):
                ta, tb = a.findall(q("w:t")), b.findall(q("w:t"))
                if ta and tb:
                    ta[-1].text = (ta[-1].text or "") + "".join(
                        t.text or "" for t in tb
                    )
                else:
                    for t in tb:
                        a.append(t)
                parent.remove(b)
                kids.pop(i + 1)
                continue
            i += 1
    for t in root.iter(q("w:t")):
        if not (t.text or ""):
            t.getparent().remove(t)
        else:
            t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    for r in list(root.iter(q("w:r"))):
        if len(r) == 0 or all(c.tag == q("w:rPr") for c in r):
            if r.getparent() is not None and not len(
                [c for c in r if c.tag != q("w:rPr")]
            ):
                r.getparent().remove(r)
    return root


def closing_tag(tag: str) -> str:
    """``{%p if x %}`` -> ``{%p endif %}``; ``{%tr for i in xs %}`` ->
    ``{%tr endfor %}``; ``{% if x %}`` -> ``{% endif %}``."""
    m = re.match(r"^\{%-?\s*(?:(p|tr|tc|r)\s+)?(if|for)\b", tag.strip())
    if not m:
        raise ValueError("not an opening if/for tag: %r" % tag)
    prefix = m.group(1)
    word = "endif" if m.group(2) == "if" else "endfor"
    return "{%%%s %s %%}" % (prefix, word) if prefix else "{%% %s %%}" % word


def string_apply(text: str, entry) -> str:
    """The paragraph text after one inline entry (plain string operations;
    the invariant check uses this as the independent expectation)."""
    s, e = entry.span
    if entry.op == "wrap_variable":
        return text[:s] + entry.tag + text[e:]
    if entry.op in ("remove_alternative", "remove_scaffolding"):
        return text[:s] + text[e:]
    if entry.op == "insert_control":
        return text[:s] + entry.tag + text[s:]
    if entry.op == "wrap_condition":
        return text[:s] + entry.tag + text[s:e] + closing_tag(entry.tag) + text[e:]
    return text


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# =============================================================================
# The editing engine
# =============================================================================


@dataclass
class EntryResult:
    row_id: str
    op: str
    paragraph_id: str
    runs_replaced: int = 0
    uniform_formatting: bool = True
    policy: str = "uniform"
    warning: str | None = None
    comment_id: int | None = None


@dataclass
class _Ctx:
    pkg: Any
    tracked: bool
    author: str
    date: str
    next_id: int
    results: list[EntryResult] = field(default_factory=list)
    comments: list[tuple[int, str, str]] = field(default_factory=list)
    comment_text: Callable[[Any], str] | None = None
    expect: dict[int, str] = field(default_factory=dict)
    first_id: int = 0
    comment_start: int = 0
    original: dict[int, str] = field(default_factory=dict)

    @property
    def view(self):
        # Tracked mode reads its own earlier edits as accepted.
        return accepted_view if self.tracked else base_view

    def rid(self) -> str:
        self.next_id += 1
        return str(self.next_id)

    def change(self, kind: str):
        return _ox().element(
            "w:" + kind,
            {"w:id": self.rid(), "w:author": self.author, "w:date": self.date},
        )


def _refuse(entry, reason: str, **extra):
    span = list(entry.span) if entry.span is not None else None
    raise TagRefused(
        "%s at %s %s: %s" % (entry.row_id, entry.paragraph_id, span, reason),
        hint="Fix the plan row or the source; tagging never guesses.",
        details={
            "row_id": entry.row_id,
            "paragraph_id": entry.paragraph_id,
            "span": span,
            "reason": reason,
            **extra,
        },
    )


def _text_el(name: str, text: str):
    el = _ox().element(name, text=text)
    el.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    return el


def _new_run(rpr, text: str):
    r = _ox().element("w:r")
    if rpr is not None:
        r.append(copy.deepcopy(rpr))
    r.append(_text_el("w:t", text))
    return r


def _split_run(run, t_el, off: int):
    """Split ``run`` so that character ``off`` of ``t_el`` starts a new run;
    returns the right-hand run (inserted after ``run``)."""
    kids = [c for c in run if c.tag != q("w:rPr")]
    i = kids.index(t_el)
    txt = t_el.text or ""
    right = _ox().element("w:r")
    for k, v in run.attrib.items():
        right.set(k, v)
    rpr = run.find(q("w:rPr"))
    if rpr is not None:
        right.append(copy.deepcopy(rpr))
    if off < len(txt):
        right.append(_text_el("w:t", txt[off:]))
    for c in kids[i + 1 :]:
        right.append(c)
    if off > 0:
        t_el.text = txt[:off]
        t_el.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    else:
        run.remove(t_el)
    run.addnext(right)
    return right


def _existing_change(el, ctx: _Ctx) -> str | None:
    """A tracked change already in the base (not one this run made)."""
    for kind in TRACKED_KINDS:
        for c in el.iter(q("w:" + kind)):
            v = c.get(q("w:id")) or ""
            mine = (
                c.get(q("w:author")) == ctx.author
                and v.isdigit()
                and int(v) > ctx.first_id
            )
            if not mine:
                return kind
    return None


def _check_paragraph(p, entry, ctx: _Ctx) -> list[Atom]:
    kind = _existing_change(p, ctx)
    if kind:
        _refuse(entry, "the paragraph holds an existing tracked change (%s)" % kind)
    for a in p.iterancestors():
        if ln(a) == "txbxContent":
            _refuse(
                entry,
                "the paragraph is in a text box, which Word stores twice; "
                "tagging one copy would leave the other stale",
            )
    key = id(p)
    first = ctx.original.setdefault(key, entry.expected_paragraph_text)
    if entry.expected_paragraph_text != first:
        _refuse(entry, "two plan rows disagree about this paragraph's text")
    al = atoms(p, ctx.view)
    text = "".join(a.ch for a in al)
    if text != ctx.expect.get(key, first):
        _refuse(
            entry,
            "paragraph text changed since the plan was made",
            found=text,
        )
    return al


def _span_atoms(p, entry, al: list[Atom]) -> list[Atom]:
    s, e = entry.span
    if not (0 <= s <= e <= len(al)):
        _refuse(entry, "span out of range")
    lit = "".join(a.ch for a in al[s:e])
    if lit != entry.literal:
        _refuse(
            entry, "literal mismatch: %r is %r in the source" % (entry.literal, lit)
        )
    return al[s:e]


def _guard_atoms(entry, span: list[Atom], p) -> None:
    for a in span:
        if a.in_field:
            _refuse(
                entry,
                "the literal is inside a field result; Word would regenerate or "
                "ignore it",
            )
        if ln(a.el) != "t":
            _refuse(entry, "the span holds a %s, not plain text" % ln(a.el))
        parent = a.run.getparent() if a.run is not None else None
        if parent is not p:
            what = ln(parent) if parent is not None else "?"
            reason = {
                "sdt": "the literal is inside a content control",
                "sdtContent": "the literal is inside a content control",
                "hyperlink": "the literal is inside a hyperlink",
                "smartTag": "the literal is inside a smart tag",
                "customXml": "the literal is inside custom XML markup",
                "fldSimple": "the literal is inside a field result",
            }.get(what, "the literal is inside <%s>; only plain runs are tagged" % what)
            _refuse(entry, reason)


def _isolate(p, entry, span: list[Atom]) -> list:
    """Split runs at the span edges; return the sibling elements covering it."""
    last = span[-1]
    run = last.run
    after = [c for c in run if c.tag != q("w:rPr")]
    tail_idx = after.index(last.el)
    if last.off + 1 < len(last.el.text or "") or any(
        True for _ in after[tail_idx + 1 :]
    ):
        _split_run(run, last.el, last.off + 1)
    last_run = run
    first = span[0]
    run = first.run
    kids = [c for c in run if c.tag != q("w:rPr")]
    if first.off > 0 or kids.index(first.el) > 0:
        first_run = _split_run(run, first.el, first.off)
        if run is last_run:
            last_run = first_run
    else:
        first_run = run
    sib, cur = [], first_run
    while True:
        sib.append(cur)
        if cur is last_run:
            break
        cur = cur.getnext()
        if cur is None:
            _refuse(entry, "the span runs past the end of the paragraph")
    for x in sib:
        if ln(x) in RANGE_MARKERS:
            _refuse(
                entry,
                "the span crosses a %s; accepting or rendering would orphan it" % ln(x),
                marker=ln(x),
            )
        if ln(x) not in ("r", "proofErr"):
            _refuse(entry, "the span crosses <%s>" % ln(x))
    for r in sib:
        if ln(r) != "r":
            continue
        for c in r:
            if c.tag not in (q("w:rPr"), q("w:t")):
                _refuse(entry, "a run in the span holds <%s>" % ln(c))
    return sib


def _choose_rpr(entry, runs: list) -> tuple[Any, bool, str | None]:
    texted = [r for r in runs if "".join(t.text or "" for t in r.findall(q("w:t")))]
    rprs = [r.find(q("w:rPr")) for r in texted]
    canons = [canon(x) for x in rprs]
    uniform = len(set(canons)) <= 1
    if uniform:
        return (rprs[0] if rprs else None), True, None
    policy = entry.format_policy or "uniform"
    if policy == "first_char":
        return (
            rprs[0],
            False,
            "the literal had %d formats; the tag took the first" % len(set(canons)),
        )
    _refuse(
        entry,
        "the literal spans %d differently formatted runs; narrow the span or set "
        "format_policy: first_char" % len(set(canons)),
        formats=len(set(canons)),
    )


def _replace(p, entry, ctx: _Ctx, new_text: str) -> EntryResult:
    al = _check_paragraph(p, entry, ctx)
    span = _span_atoms(p, entry, al)
    res = EntryResult(entry.row_id, entry.op, entry.paragraph_id)
    if not span:
        if new_text:
            return _insert_at(p, entry, ctx, entry.span[0], new_text, al)
        return res
    _guard_atoms(entry, span, p)
    sib = _isolate(p, entry, span)
    runs = [x for x in sib if ln(x) == "r"]
    rpr, uniform, warning = _choose_rpr(entry, runs)
    res.runs_replaced = len(runs)
    res.uniform_formatting = uniform
    res.policy = entry.format_policy or "uniform"
    res.warning = warning
    rpr = copy.deepcopy(rpr) if rpr is not None else None
    anchor_first = sib[0]
    if ctx.tracked:
        d = ctx.change("del")
        anchor_first.addprevious(d)
        for x in sib:
            d.append(x)
            for t in x.iter(q("w:t")):
                t.tag = q("w:delText")
        last = d
        if new_text:
            ins = ctx.change("ins")
            ins.append(_new_run(rpr, new_text))
            d.addnext(ins)
            last = ins
        _comment(ctx, entry, d, last, res)
    else:
        if new_text:
            anchor_first.addprevious(_new_run(rpr, new_text))
        for x in sib:
            p.remove(x)
    return res


def _insert_at(p, entry, ctx: _Ctx, pos: int, text: str, al: list[Atom]):
    """Insert ``text`` as a new run at character ``pos``."""
    res = EntryResult(entry.row_id, entry.op, entry.paragraph_id)
    if pos < len(al):
        a = al[pos]
        _guard_atoms(entry, [a], p)
        if pos > 0 and al[pos - 1].in_field:
            _refuse(entry, "the insertion point is inside a field result")
        right = (
            _split_run(a.run, a.el, a.off)
            if (a.off > 0 or [c for c in a.run if c.tag != q("w:rPr")].index(a.el) > 0)
            else a.run
        )
        rpr_src = al[pos - 1].run if pos > 0 else right
        new = _new_run(_rpr_of(rpr_src), text)
        right.addprevious(new)
    else:
        if al:
            last = al[-1]
            _guard_atoms(entry, [last], p)
            ref = last.run
            new = _new_run(_rpr_of(ref), text)
            ref.addnext(new)
        else:
            new = _new_run(None, text)
            p.append(new)
    if ctx.tracked:
        ins = ctx.change("ins")
        new.addprevious(ins)
        ins.append(new)
        _comment(ctx, entry, ins, ins, res)
    return res


def _rpr_of(run):
    rpr = run.find(q("w:rPr")) if run is not None else None
    return copy.deepcopy(rpr) if rpr is not None else None


def _note(ctx: _Ctx, entry, res: EntryResult, el):
    """Comment on the first tracked change inside a new or deleted block."""
    if ctx.tracked and ctx.comment_text is not None:
        for kind in ("ins", "del"):
            change = next(
                (c for c in el.iter(q("w:" + kind)) if ln(c.getparent()) == "p"), None
            )
            if change is not None:
                _comment(ctx, entry, change, change, res)
                break
    return el


def _comment(ctx: _Ctx, entry, first, last, res: EntryResult) -> None:
    if ctx.comment_text is None:
        return
    text = ctx.comment_text(entry)
    if text is None:
        return  # e.g. headers and footers, which cannot hold comments
    if any(c[2] == entry.row_id for c in ctx.comments):
        return  # one comment per row
    cid = ctx.comment_start + len(ctx.comments)
    ctx.comments.append((cid, text, entry.row_id))
    ox = _ox()
    first.addprevious(ox.element("w:commentRangeStart", {"w:id": str(cid)}))
    end = ox.element("w:commentRangeEnd", {"w:id": str(cid)})
    last.addnext(end)
    ref = ox.element("w:r")
    rpr = ox.subelement(ref, "w:rPr")
    ox.subelement(rpr, "w:rStyle", {"w:val": "CommentReference"})
    ox.subelement(ref, "w:commentReference", {"w:id": str(cid)})
    end.addnext(ref)
    res.comment_id = cid


# --- block edits ---------------------------------------------------------------


def _control_paragraph(ctx: _Ctx, text: str):
    ox = _ox()
    p = ox.element("w:p")
    run = _new_run(None, text)
    if ctx.tracked:
        ppr = ox.subelement(p, "w:pPr")
        rpr = ox.subelement(ppr, "w:rPr")
        rpr.append(ctx.change("ins"))
        ins = ctx.change("ins")
        ins.append(run)
        p.append(ins)
    else:
        p.append(run)
    return p


def _control_row(ctx: _Ctx, model_row, text: str):
    """A row shaped like ``model_row`` (same cells), its first cell holding
    ``text`` and the others one empty paragraph."""
    ox = _ox()
    row = ox.element("w:tr")
    trpr = model_row.find(q("w:trPr"))
    trpr = copy.deepcopy(trpr) if trpr is not None else None
    if ctx.tracked:
        if trpr is None:
            trpr = ox.element("w:trPr")
        trpr.append(ctx.change("ins"))
    if trpr is not None:
        row.append(trpr)
    cells = [c for c in model_row if c.tag == q("w:tc")]
    for i, cell in enumerate(cells):
        tc = ox.subelement(row, "w:tc")
        tcpr = cell.find(q("w:tcPr"))
        if tcpr is not None:
            tcpr = copy.deepcopy(tcpr)
            for vm in tcpr.findall(q("w:vMerge")):
                tcpr.remove(vm)
            tc.append(tcpr)
        if i == 0:
            tc.append(_control_paragraph(ctx, text))
        else:
            p = ox.element("w:p")
            if ctx.tracked:
                ppr = ox.subelement(p, "w:pPr")
                rpr = ox.subelement(ppr, "w:rPr")
                rpr.append(ctx.change("ins"))
            tc.append(p)
    return row


def _row_of(p, entry):
    cur = p.getparent()
    while cur is not None and ln(cur) != "tr":
        cur = cur.getparent()
    if cur is None:
        _refuse(entry, "a row tag needs a paragraph inside a table row")
    return cur


def _delete_paragraph(p, entry, ctx: _Ctx, res: EntryResult) -> None:
    if ctx.tracked:
        ox = _ox()
        runs = [c for c in p if ln(c) not in ("pPr",)]
        if runs:
            d = ctx.change("del")
            runs[0].addprevious(d)
            for x in runs:
                d.append(x)
                for t in x.iter(q("w:t")):
                    t.tag = q("w:delText")
        ppr = p.find(q("w:pPr"))
        if ppr is None:
            ppr = ox.element("w:pPr")
            p.insert(0, ppr)
        rpr = ppr.find(q("w:rPr"))
        if rpr is None:
            rpr = ox.subelement(ppr, "w:rPr")
        rpr.append(ctx.change("del"))
    else:
        p.getparent().remove(p)


# =============================================================================
# Driver
# =============================================================================


def _check_entry(entry) -> None:
    if entry.op not in OPS:
        _refuse(entry, "unknown op %r" % entry.op)
    added = entry.tag or ""
    if entry.op in ("insert_control", "wrap_condition", "loop_rows", "wrap_variable"):
        if not added.strip():
            _refuse(entry, "the op needs a tag")
    if added and not _TAG_ONLY.match(added) and not entry.wording_origin:
        _refuse(
            entry,
            "the tag adds text that is not tag syntax and records no wording origin "
            "(hard rule 1: never invent operative text)",
        )
    if entry.op in ("remove_alternative", "remove_scaffolding") and added:
        _refuse(entry, "a removal inserts nothing")


def _resolve_all(pkg, plan) -> list[tuple[Any, str, Any, Any]]:
    names = pkg.names()
    roots: dict[str, Any] = {}
    out = []
    for entry in plan.entries:
        _check_entry(entry)
        part, idx = resolve_part(entry.paragraph_id, names)
        if part not in roots:
            roots[part] = pkg.xml(part)
        paras = paragraphs(roots[part])
        if not 0 <= idx < len(paras):
            _refuse(entry, "no paragraph %d in %s" % (idx, part))
        end = paras[idx]
        if entry.end_paragraph_id:
            epart, eidx = resolve_part(entry.end_paragraph_id, names)
            if epart != part or not idx <= eidx < len(paras):
                _refuse(
                    entry,
                    "end paragraph %s is not after the start" % entry.end_paragraph_id,
                )
            end = paras[eidx]
        out.append((entry, part, paras[idx], end))
    return out


def run_plan(
    base: Path,
    plan,
    out: Path,
    *,
    tracked: bool,
    author: str = AUTHOR,
    date: str | None = None,
    comment_text: Callable[[Any], str] | None = None,
    comment_start: int = 0,
) -> tuple[list[EntryResult], list[tuple[int, str, str]], Any]:
    """Apply ``plan`` to a copy of ``base``; returns (results, comments, pkg)
    *without saving* (the caller adds comment parts, then saves to ``out``)."""
    from coquill_engine import util

    base, out = Path(base), Path(out)
    if out.resolve() == base.resolve():
        raise TagRefused(
            "refusing to write over the base %s (AUT-9)" % base.name,
            details={"reason": "out is the base"},
        )
    digest = sha256_file(base)
    if plan.base_sha256 and digest != plan.base_sha256:
        raise TagRefused(
            "the base file is not the one the plan was made from (sha256 %s, plan %s)"
            % (digest[:12], plan.base_sha256[:12]),
            details={"reason": "base hash differs", "sha256": digest},
        )
    ox = _ox()
    pkg = ox.open_package(base)
    max_id = 1000
    for part in story_parts(pkg.names()):
        for kind in TRACKED_KINDS:
            for el in pkg.xml(part).iter(q("w:" + kind)):
                v = el.get(q("w:id")) or ""
                if v.isdigit():
                    max_id = max(max_id, int(v))
    ctx = _Ctx(
        pkg=pkg,
        tracked=tracked,
        author=author,
        date=date or _date(util),
        next_id=max_id,
        comment_text=comment_text,
        first_id=max_id,
        comment_start=comment_start,
    )
    resolved = _resolve_all(pkg, plan)
    touched: set[str] = set()
    # Span edits, grouped by paragraph, right to left.
    by_para: dict[int, list] = {}
    order: list[int] = []
    for entry, part, p, end in resolved:
        if entry.block in ("p", "tr", "tc"):
            continue
        key = id(p)
        if key not in by_para:
            by_para[key] = []
            order.append(key)
        by_para[key].append((entry, part, p))
    for key in order:
        items = by_para[key]
        items = sorted(items, key=lambda x: (-x[0].span[0], -x[0].span[1]))
        for (a, _, _), (b, _, _) in zip(items, items[1:]):
            if b.span[1] > a.span[0]:
                _refuse(a, "overlaps plan row %s in the same paragraph" % b.row_id)
        for entry, part, p in items:
            touched.add(part)
            ctx.results.append(_span_entry(p, entry, ctx))
            ctx.expect[id(p)] = string_apply(
                ctx.expect.get(id(p), entry.expected_paragraph_text), entry
            )
    # Block edits, on elements resolved before any change.
    for entry, part, p, end in resolved:
        if entry.block not in ("p", "tr", "tc"):
            continue
        touched.add(part)
        ctx.results.append(_block_entry(p, end, entry, ctx))
    for part in touched:
        pkg.set_xml(part, pkg.xml(part))
    return ctx.results, ctx.comments, pkg


def _date(util) -> str:
    try:
        return util.utc_now_iso()
    except Exception:  # noqa: BLE001 - util not built yet
        import os

        return os.environ.get("COQUILL_NOW", DEFAULT_DATE)


def _span_entry(p, entry, ctx: _Ctx) -> EntryResult:
    if entry.op == "wrap_variable":
        return _replace(p, entry, ctx, entry.tag)
    if entry.op in ("remove_alternative", "remove_scaffolding"):
        return _replace(p, entry, ctx, "")
    if entry.op == "insert_control":
        al = _check_paragraph(p, entry, ctx)
        _span_atoms(p, entry, al) if entry.span[1] > entry.span[0] else None
        return _insert_at(p, entry, ctx, entry.span[0], entry.tag, al)
    if entry.op == "wrap_condition":
        al = _check_paragraph(p, entry, ctx)
        _span_atoms(p, entry, al)
        try:
            close = closing_tag(entry.tag)
        except ValueError:
            _refuse(entry, "wrap_condition needs an opening {% if %} tag")
        res = _insert_at(p, entry, ctx, entry.span[1], close, al)
        al = atoms(p, ctx.view)
        _insert_at(p, entry, ctx, entry.span[0], entry.tag, al)
        return res
    _refuse(entry, "op %s needs block p or tr" % entry.op)


def _block_entry(p, end, entry, ctx: _Ctx) -> EntryResult:
    res = EntryResult(entry.row_id, entry.op, entry.paragraph_id)
    if entry.block == "tc":
        _refuse(entry, "cell tags ({%tc %}) are not supported by the tagger")
    for x in (p, end):
        kind = _existing_change(x, ctx)
        if kind:
            _refuse(entry, "the paragraph holds an existing tracked change (%s)" % kind)
    if entry.op in ("remove_alternative", "remove_scaffolding"):
        if entry.block != "p":
            _refuse(entry, "only whole paragraphs can be removed as a block")
        seq = _paragraph_range(p, end, entry)
        text = "\n".join(para_text(x) for x in seq)
        if text != entry.literal:
            _refuse(entry, "literal mismatch for the removed paragraphs", found=text)
        for x in seq:
            if (
                x.find(q("w:pPr")) is not None
                and x.find(q("w:pPr")).find(q("w:sectPr")) is not None
            ):
                _refuse(entry, "a removed paragraph carries a section break")
            _delete_paragraph(x, entry, ctx, res)
            _note(ctx, entry, res, x)
        return res
    if entry.op == "insert_control":
        if entry.block == "p":
            p.addprevious(_note(ctx, entry, res, _control_paragraph(ctx, entry.tag)))
        else:
            row = _row_of(p, entry)
            row.addprevious(_note(ctx, entry, res, _control_row(ctx, row, entry.tag)))
        return res
    if entry.op in ("wrap_condition", "loop_rows"):
        try:
            close = closing_tag(entry.tag)
        except ValueError:
            _refuse(entry, "%s needs an opening if/for tag" % entry.op)
        want = "tr" if entry.op == "loop_rows" else entry.block
        if want != entry.block:
            _refuse(entry, "loop_rows uses block tr")
        prefix = re.match(r"^\{%-?\s*(p|tr)\s", entry.tag.strip())
        if not prefix or prefix.group(1) != entry.block:
            _refuse(
                entry,
                "a %s block needs a {%%%s ... %%} tag (whole-paragraph conditions "
                "use paragraph tags)" % (entry.block, entry.block),
            )
        if entry.block == "p":
            if p.getparent() is not end.getparent():
                _refuse(entry, "start and end paragraphs are not in the same container")
            p.addprevious(_note(ctx, entry, res, _control_paragraph(ctx, entry.tag)))
            end.addnext(_control_paragraph(ctx, close))
        else:
            first, last = _row_of(p, entry), _row_of(end, entry)
            if first.getparent() is not last.getparent():
                _refuse(entry, "start and end rows are not in the same table")
            first.addprevious(
                _note(ctx, entry, res, _control_row(ctx, first, entry.tag))
            )
            last.addnext(_control_row(ctx, last, close))
        return res
    _refuse(entry, "op %s does not take block %s" % (entry.op, entry.block))


def _paragraph_range(p, end, entry) -> list:
    seq = [p]
    cur = p
    while cur is not end:
        cur = cur.getnext()
        if cur is None or ln(cur) != "p":
            _refuse(entry, "the removed paragraphs are not consecutive siblings")
        seq.append(cur)
    return seq


def apply_plan(base, plan, out):
    """-> list of per-entry results; raises TagRefused naming location and reason."""
    results, _comments, pkg = run_plan(Path(base), plan, Path(out), tracked=False)
    pkg.save(Path(out))
    return results
