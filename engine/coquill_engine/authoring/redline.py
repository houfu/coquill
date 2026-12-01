"""AUT-13 redline (code only in Stage 1) and CoQuill's own accept. Owner: WP-I.

Redline: del/ins pairs authored "CoQuill" plus one comment per row; comments
never name another matter (cite "precedent #2, <clause>"). Accept: accepts
only CoQuill's changes, strips comments, refuses if other authors' changes
remain, then re-runs the invariant check.

The redline is made by the same editing engine as the template
(``tagger.run_plan`` with ``tracked=True``), so accepting it yields the
template. Comment text is built from the plan row id, the op and the tag
only, and cites the paragraph by position ("precedent #1, body paragraph
42"): it never quotes a literal, so no source value reaches a comment.
Comments go on body paragraphs only (Word does not anchor comments in
headers or footers). Whether Word opens the redline without repair, and
whether Word's own Accept All agrees, is the owner's product check 10.
"""

from __future__ import annotations

from pathlib import Path

from coquill_engine.authoring import tagger as T

COMMENTS_TYPE = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments"
)
COMMENTS_CT = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"
)
COMMENT_PARTS = (
    "word/comments.xml",
    "word/commentsExtended.xml",
    "word/commentsIds.xml",
    "word/commentsExtensible.xml",
)
_OP_WORDS = {
    "wrap_variable": "replaced the text with",
    "remove_alternative": "removed the alternative",
    "remove_scaffolding": "removed form scaffolding",
    "insert_control": "inserted",
    "wrap_condition": "made the text conditional with",
    "loop_rows": "repeated the rows with",
}


def q(name: str) -> str:
    return T.q(name)


def comment_text(entry, precedent: int = 1) -> str | None:
    """Comment for one plan row. Never quotes the literal (a source value)."""
    story = entry.paragraph_id.rsplit("/", 2)[1]
    if story != "body":
        return None
    index = int(entry.paragraph_id.rsplit("/", 1)[1])
    words = _OP_WORDS.get(entry.op, entry.op)
    tag = (" " + entry.tag) if entry.tag else ""
    return "CoQuill, plan row %s: %s%s. Evidence: precedent #%d, body paragraph %d." % (
        entry.row_id,
        words,
        tag,
        precedent,
        index,
    )


def make_redline(base, plan, out, *, date: str | None = None):
    """Writes build/redline.docx."""
    from coquill_engine.word import ox

    out = Path(out)
    existing = ox.open_package(Path(base))
    start = 0
    if existing.has("word/comments.xml"):
        ids = [
            int(c.get(q("w:id")))
            for c in existing.xml("word/comments.xml").findall(q("w:comment"))
            if (c.get(q("w:id")) or "").isdigit()
        ]
        start = max(ids, default=-1) + 1
    results, comments, pkg = T.run_plan(
        Path(base),
        plan,
        out,
        tracked=True,
        date=date,
        comment_text=comment_text,
        comment_start=start,
    )
    if comments:
        from coquill_engine import util

        stamp = date or T._date(util)
        if pkg.has("word/comments.xml"):
            root = pkg.xml("word/comments.xml")
        else:
            root = ox.element("w:comments")
        for cid, text, _row in comments:
            c = ox.subelement(
                root,
                "w:comment",
                {
                    "w:id": str(cid),
                    "w:author": T.AUTHOR,
                    "w:initials": "CQ",
                    "w:date": stamp,
                },
            )
            p = ox.subelement(c, "w:p")
            r = ox.subelement(p, "w:r")
            rpr = ox.subelement(r, "w:rPr")
            ox.subelement(rpr, "w:rStyle", {"w:val": "CommentReference"})
            ox.subelement(r, "w:annotationRef")
            r2 = ox.subelement(p, "w:r")
            t = ox.subelement(r2, "w:t")
            t.text = text
        if pkg.has("word/comments.xml"):
            pkg.set_xml("word/comments.xml", root)
            pkg.save(out)
            return out
        pkg.write("word/comments.xml", ox.serialize(root), content_type=COMMENTS_CT)
        main = pkg.main_part()
        rels_name = pkg.rels_part(main)
        if not pkg.has(rels_name):
            pkg.write(
                rels_name,
                b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                b'<Relationships xmlns="http://schemas.openxmlformats.org/package/'
                b'2006/relationships"/>',
            )
        rels = pkg.xml(rels_name)
        ids = {r.get("Id") for r in rels}
        n = 1
        while "rIdCq%d" % n in ids:
            n += 1
        rels.append(
            ox.element(
                "pr:Relationship",
                {"Id": "rIdCq%d" % n, "Type": COMMENTS_TYPE, "Target": "comments.xml"},
            )
        )
        pkg.set_xml(rels_name, rels)
    pkg.save(out)
    return out


def _is_coquill(el, author: str) -> bool:
    return el.get(q("w:author")) == author


def accept(redline, out, plan, *, base=None, author: str = T.AUTHOR):
    """-> template path; raises InvariantFailed / StateConflict.

    ``base`` (an extension of the frozen signature): when given, the invariant
    check runs on the accepted template and a FAIL raises InvariantFailed."""
    from coquill_engine.errors import InvariantFailed, StateConflict
    from coquill_engine.word import ox

    redline, out = Path(redline), Path(out)
    if out.resolve() == redline.resolve():
        raise StateConflict("accept writes a new file; it never overwrites the redline")
    pkg = ox.open_package(redline)
    stories = T.story_parts(pkg.names())
    others = []
    for part in stories:
        root = pkg.xml(part)
        for kind in T.TRACKED_KINDS:
            for el in root.iter(q("w:" + kind)):
                if not _is_coquill(el, author):
                    others.append((part, kind, el.get(q("w:author"))))
    if others:
        raise StateConflict(
            "the redline holds %d tracked change(s) by other authors; resolve them "
            "in Word first" % len(others),
            hint="Accept or reject the other authors' changes, then run accept again.",
            details={"others": [list(o) for o in others[:20]]},
        )
    for part in stories:
        root = pkg.xml(part)
        _accept_part(root, author)
        pkg.set_xml(part, root)
    for part in COMMENT_PARTS:
        pkg.remove(part)
    # a .rels part left with no relationship (e.g. the one make_redline had
    # to create for its comments) is removed
    for name in list(pkg.names()):
        if name.endswith(".rels") and name != "_rels/.rels":
            if not pkg.relationships_of_rels(name):
                pkg.parts.pop(name, None)
    pkg.save(out)
    if base is not None:
        from coquill_engine.authoring import invariant

        report = invariant.check(Path(base), out, plan)
        if report.result != "PASS":
            raise InvariantFailed(
                "the accepted template fails the invariant check",
                details={
                    "failed": [c.name for c in report.checks if c.status == "FAIL"],
                    "missing": report.missing,
                    "unplanned": report.unplanned[:10],
                },
            )
    return out


def _accept_part(root, author: str) -> None:
    from coquill_engine.errors import StateConflict

    ln = T.ln
    for tr in list(root.iter(q("w:tr"))):
        trpr = tr.find(q("w:trPr"))
        if trpr is None:
            continue
        for x in list(trpr):
            if ln(x) == "del" and _is_coquill(x, author):
                tr.getparent().remove(tr)
                break
            if ln(x) == "ins" and _is_coquill(x, author):
                _drop(x)
    for p in list(root.iter(q("w:p"))):
        ppr = p.find(q("w:pPr"))
        rpr = ppr.find(q("w:rPr")) if ppr is not None else None
        if rpr is None:
            continue
        for x in list(rpr):
            if ln(x) == "del" and _is_coquill(x, author):
                rest = [
                    c
                    for c in p
                    if ln(c)
                    not in ("pPr", "del", "commentRangeStart", "commentRangeEnd")
                    and not (
                        ln(c) == "r" and c.find(q("w:commentReference")) is not None
                    )
                ]
                if rest:
                    raise StateConflict(
                        "a deleted paragraph mark has text left in its paragraph"
                    )
                if p.getparent() is not None:
                    p.getparent().remove(p)
                break
            if ln(x) == "ins" and _is_coquill(x, author):
                _drop(x)
    for el in list(root.iter(q("w:del"))):
        if _is_coquill(el, author) and el.getparent() is not None:
            el.getparent().remove(el)
    for el in list(root.iter(q("w:ins"))):
        if not _is_coquill(el, author) or el.getparent() is None:
            continue
        parent = el.getparent()
        i = parent.index(el)
        for c in reversed(list(el)):
            parent.insert(i, c)
        parent.remove(el)
    for el in list(root.iter(q("w:commentRangeStart"), q("w:commentRangeEnd"))):
        el.getparent().remove(el)
    for el in list(root.iter(q("w:commentReference"))):
        r = el.getparent()
        r.remove(el)
        if all(c.tag == q("w:rPr") for c in r) and r.getparent() is not None:
            r.getparent().remove(r)


def _drop(el) -> None:
    parent = el.getparent()
    parent.remove(el)
    while (
        parent is not None
        and T.ln(parent) in ("rPr", "pPr", "trPr")
        and len(parent) == 0
    ):
        grand = parent.getparent()
        grand.remove(parent)
        parent = grand


__all__ = ["make_redline", "accept", "comment_text", "COMMENT_PARTS"]
