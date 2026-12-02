"""S4 invariant check, plan-aware (AUT-6). Owner: WP-I.

Check names (InvariantCheck.name): parts_identical, rels_content_types,
inventory_matches_plan, accept_safety, other_authors_unchanged, revert_text,
revert_formatting, revert_structure (pPr/numbering/tables/sections),
canonical_xml, scrub_declared. Must catch all eight planted defects of
spike 2 (tests/authoring/test_planted_defects.py). ``template`` may be a
redline-form document: CoQuill-authored del/ins pairs are then the
inventory compared with the plan, and the revert is a reject of those pairs
(DESIGN.md §12.5).

The check never compares the template with the tagger's own output: a
tagger bug would then pass its own proof. Instead it reverts in place and
compares with the base.

* Redline form: CoQuill's changes are rejected (insertions dropped,
  deletions restored, inserted paragraphs and rows removed, CoQuill comment
  anchors removed); the result must equal the base.
* Template form: the paragraphs the plan inserts (control paragraphs and
  rows) are matched and set aside; each planned paragraph's text must equal
  the base text with the plan applied by plain string operations
  (``tagger.string_apply``), and its per-character formatting must equal the
  base's with each tag carrying the formatting of its literal's first
  character; every other paragraph, and the part's skeleton, must equal the
  base.

Equality is checked as text (every tracked view), per-character formatting
(runs merged, rsids ignored), paragraph properties and numbering, table
structure, sections, and canonical XML after merging the runs tagging splits.
Canonical XML equal only once rsids and proofErr are ignored is a WARN.
"""

from __future__ import annotations

import copy
import difflib
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from coquill_engine.authoring import tagger as T
from coquill_engine.schema.authoring import InvariantCheck, InvariantReport

COMMENT_PART = re.compile(r"^word/comments(Extended|Ids|Extensible)?\.xml$")
_SPECIAL = ("word/_rels/document.xml.rels", "[Content_Types].xml")
_SCRUB_PARTS = ("docProps/core.xml", "docProps/app.xml", "docProps/custom.xml")


def q(name: str) -> str:
    return T.q(name)


ln = T.ln


def plan_sha256(plan) -> str:
    from coquill_engine.schema._base import to_jsonable

    data = json.dumps(to_jsonable(plan), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


class _Report:
    def __init__(self) -> None:
        self.checks: list[InvariantCheck] = []
        self.unplanned: list[dict[str, Any]] = []
        self.missing: list[str] = []

    def add(
        self, name: str, status: str, part: str | None = None, detail: str | None = None
    ):
        self.checks.append(InvariantCheck(name, status, part, detail))

    def unplanned_at(self, check: str, part: str, index, **data):
        self.unplanned.append(
            {"check": check, "part": part, "paragraph": index, **data}
        )


def _is_coquill(el, author: str) -> bool:
    return el.get(q("w:author")) == author


def is_redline(pkg, author: str = T.AUTHOR) -> bool:
    for part in T.story_parts(pkg.names()):
        root = pkg.xml(part)
        for kind in ("ins", "del"):
            for el in root.iter(q("w:" + kind)):
                if _is_coquill(el, author):
                    return True
    return False


def check(base, template, plan, *, author: str = T.AUTHOR):
    """-> schema.authoring.InvariantReport."""
    from coquill_engine.word import ox

    base, template = Path(base), Path(template)
    rep = _Report()
    b_pkg = ox.open_package(base)
    reference = b_pkg
    tmp = None
    if plan.scrub:
        tmp = _scrubbed_reference(base, template, plan)
        reference = ox.open_package(tmp)
    try:
        t_pkg = ox.open_package(template)
        redline = is_redline(t_pkg, author)
        _parts(rep, reference, t_pkg, plan, redline)
        story = T.story_parts(sorted(set(b_pkg.names()) | set(t_pkg.names())))
        entries_by_part = _entries_by_part(plan, b_pkg.names())
        for part in story:
            if not (b_pkg.has(part) and t_pkg.has(part)):
                rep.add("parts_identical", "FAIL", part, "story part added or removed")
                continue
            b_root, t_root = b_pkg.xml(part), t_pkg.xml(part)
            _others(rep, part, b_root, t_root, author)
            entries = entries_by_part.get(part, [])
            if redline:
                _redline_part(rep, part, b_root, t_root, entries, author)
            else:
                _template_part(rep, part, b_root, t_root, entries)
    finally:
        if tmp is not None and tmp.exists():
            tmp.unlink()
    result = "FAIL" if any(c.status == "FAIL" for c in rep.checks) else "PASS"
    return InvariantReport(
        result=result,
        template_sha256=T.sha256_file(template),
        base_sha256=T.sha256_file(base),
        plan_sha256=plan_sha256(plan),
        checks=rep.checks,
        unplanned=rep.unplanned,
        missing=sorted(set(rep.missing)),
    )


# --- package parts -------------------------------------------------------------


def _scrubbed_reference(base: Path, template: Path, plan) -> Path:
    """The base with only the plan's declared scrub applied, written next to
    the template (inside the workspace) and deleted after the check."""
    from coquill_engine.word.scrub import DEFAULT_SCRUB, canonical, scrub

    declared = {canonical(i) for i in plan.scrub}
    keep = [i for i in DEFAULT_SCRUB if canonical(i) not in declared]
    out = template.with_name("." + template.stem + ".scrubref.tmp")
    scrub(base, out, keep=keep, remove=list(plan.scrub))
    return out


def _rels(data: bytes) -> set:
    from coquill_engine.word import ox

    root = ox.parse_xml(data)
    return {
        (e.get("Id"), e.get("Type"), e.get("Target"), e.get("TargetMode")) for e in root
    }


def _ct(data: bytes) -> set:
    from coquill_engine.word import ox

    root = ox.parse_xml(data)
    return {
        (ln(e), e.get("PartName") or e.get("Extension"), e.get("ContentType"))
        for e in root
    }


def _same_part(a: bytes, b: bytes) -> bool:
    if a == b:
        return True
    from coquill_engine.word import ox

    try:
        return ox.c14n(ox.parse_xml(a)) == ox.c14n(ox.parse_xml(b))
    except Exception:  # noqa: BLE001 - binary parts: bytes decide
        return False


def _same_comments(a: bytes, b: bytes, author: str = T.AUTHOR) -> bool:
    """The base's comments, with CoQuill's own comments set aside."""
    from coquill_engine.word import ox

    root = ox.parse_xml(b)
    for c in list(root):
        if c.get(q("w:author")) == author:
            root.remove(c)
    return ox.c14n(ox.parse_xml(a)) == ox.c14n(root)


def _parts(rep: _Report, ref, tpl, plan, redline: bool) -> None:
    ref_names, tpl_names = set(ref.names()), set(tpl.names())
    stories = set(T.story_parts(list(ref_names | tpl_names)))
    differ, extra, gone = [], [], []
    for name in sorted(ref_names | tpl_names):
        if name in stories or name in _SPECIAL:
            continue
        if redline and COMMENT_PART.match(name) and name not in ref_names:
            continue
        if name not in tpl_names:
            gone.append(name)
        elif name not in ref_names:
            extra.append(name)
        elif redline and name == "word/comments.xml":
            if not _same_comments(ref.read(name), tpl.read(name)):
                differ.append(name)
        elif not _same_part(ref.read(name), tpl.read(name)):
            differ.append(name)
    bad = differ + ["+" + n for n in extra] + ["-" + n for n in gone]
    rep.add(
        "parts_identical",
        "FAIL" if bad else "PASS",
        None,
        ("differ: %s" % ", ".join(bad)) if bad else "every other part identical",
    )
    for name in bad:
        rep.unplanned_at("parts_identical", name.lstrip("+-"), None, kind="part")
    problems = []
    for name, reader in (
        ("word/_rels/document.xml.rels", _rels),
        ("[Content_Types].xml", _ct),
    ):
        a = reader(ref.read(name)) if ref.has(name) else set()
        b = reader(tpl.read(name)) if tpl.has(name) else set()
        added = [x for x in b - a if not (redline and "comments" in str(x).lower())]
        removed = list(a - b)
        if added or removed:
            problems.append("%s: +%d -%d" % (name, len(added), len(removed)))
    rep.add(
        "rels_content_types",
        "FAIL" if problems else "PASS",
        None,
        "; ".join(problems) or "relationships and content types as the base",
    )
    scrub_parts = [n for n in differ if n in _SCRUB_PARTS or n == "word/settings.xml"]
    if plan.scrub:
        rep.add(
            "scrub_declared",
            "FAIL" if scrub_parts else "PASS",
            None,
            "declared: %s%s"
            % (
                ", ".join(plan.scrub),
                "; undeclared change in %s" % scrub_parts if scrub_parts else "",
            ),
        )
    else:
        rep.add(
            "scrub_declared",
            "FAIL" if scrub_parts else "PASS",
            None,
            "nothing declared"
            + ("; yet %s changed" % scrub_parts if scrub_parts else ""),
        )


# --- other authors ----------------------------------------------------------------


def _others_list(root, author: str) -> list:
    out = []
    for kind in T.TRACKED_KINDS:
        for el in root.iter(q("w:" + kind)):
            if _is_coquill(el, author):
                continue
            text = "".join(t.text or "" for t in el.iter(q("w:t"), q("w:delText")))
            out.append((kind, el.get(q("w:author")), el.get(q("w:date")), text))
    return sorted(out, key=lambda x: tuple(str(v) for v in x))


def _others(rep: _Report, part: str, b_root, t_root, author: str) -> None:
    a, b = _others_list(b_root, author), _others_list(t_root, author)
    ok = a == b
    rep.add(
        "other_authors_unchanged",
        "PASS" if ok else "FAIL",
        part,
        "base %d, template %d" % (len(a), len(b)),
    )
    if not ok:
        for item in [x for x in b if x not in a]:
            rep.unplanned_at(
                "other_authors_unchanged",
                part,
                None,
                kind=item[0],
                author=item[1],
                found=item[3],
            )


# --- plan helpers -----------------------------------------------------------------


def _entries_by_part(plan, names) -> dict[str, list]:
    out: dict[str, list] = {}
    for e in plan.entries:
        part, idx = T.resolve_part(e.paragraph_id, names)
        end = idx
        if e.end_paragraph_id:
            end = T.resolve_part(e.end_paragraph_id, names)[1]
        out.setdefault(part, []).append((e, idx, end))
    return out


def _row_paras(root):
    """id(paragraph) -> (row element, first para idx, last para idx)."""
    paras = T.paragraphs(root)
    pos = {id(p): i for i, p in enumerate(paras)}
    rows = {}
    for tr in root.iter(q("w:tr")):
        ps = [p for p in tr.iter(q("w:p"))]
        if not ps:
            continue
        first, last = pos[id(ps[0])], pos[id(ps[-1])]
        for p in ps:
            rows.setdefault(id(p), (tr, first, last))
    return rows


def _expected_items(entries, b_root) -> list[tuple[tuple, str]]:
    """Inventory items the plan calls for: (item, row_id)."""
    paras = T.paragraphs(b_root)
    rows = _row_paras(b_root)
    items = []
    for e, idx, end in entries:
        rid = e.row_id
        if e.block in ("p", "tr"):
            if e.op in ("remove_alternative", "remove_scaffolding"):
                for i in range(idx, end + 1):
                    items.append((("del_para", i, T.para_text(paras[i])), rid))
            elif e.op == "insert_control":
                if e.block == "p":
                    items.append((("ins_para", idx, e.tag), rid))
                else:
                    items.append((("ins_row", rows[id(paras[idx])][1], e.tag), rid))
            else:
                close = T.closing_tag(e.tag)
                if e.block == "p":
                    items.append((("ins_para", idx, e.tag), rid))
                    items.append((("ins_para", end + 1, close), rid))
                else:
                    items.append((("ins_row", rows[id(paras[idx])][1], e.tag), rid))
                    items.append((("ins_row", rows[id(paras[end])][2] + 1, close), rid))
            continue
        if e.op == "wrap_variable":
            items.append(((idx, e.literal, e.tag), rid))
        elif e.op in ("remove_alternative", "remove_scaffolding"):
            items.append(((idx, e.literal, ""), rid))
        elif e.op == "insert_control":
            items.append(((idx, "", e.tag), rid))
        elif e.op == "wrap_condition":
            items.append(((idx, "", e.tag), rid))
            items.append(((idx, "", T.closing_tag(e.tag)), rid))
    return items


# --- comparison ------------------------------------------------------------------


def _ppr(p) -> str:
    return T.canon(p.find(q("w:pPr")))


def _tables(root) -> list:
    sigs = []
    for tbl in root.iter(q("w:tbl")):
        rows = []
        for tr in tbl.findall(q("w:tr")):
            cells = [
                (T.canon(tc.find(q("w:tcPr"))), len(tc.findall(q("w:p"))))
                for tc in tr.findall(q("w:tc"))
            ]
            rows.append((T.canon(tr.find(q("w:trPr"))), cells))
        sigs.append(
            (T.canon(tbl.find(q("w:tblPr"))), T.canon(tbl.find(q("w:tblGrid"))), rows)
        )
    return sigs


def _sections(root) -> list:
    return [T.canon(s) for s in root.iter(q("w:sectPr"))]


def _compare_paragraph(rep, part, i, bp, tp, b_label) -> bool:
    ok = True
    bt = T.para_text(bp, T.all_view)
    tt = T.para_text(tp, T.all_view)
    if T.signature(bp, T.all_view, markup=True) != T.signature(
        tp, T.all_view, markup=True
    ):
        if bt != tt or T.para_text(bp) != T.para_text(tp):
            rep.unplanned_at(
                "revert_text", part, i, paragraph_id=b_label, expected=bt, found=tt
            )
            ok = False
        else:
            rep.unplanned_at(
                "revert_formatting", part, i, paragraph_id=b_label, found=tt
            )
            ok = False
    if _ppr(bp) != _ppr(tp):
        rep.unplanned_at("revert_structure", part, i, paragraph_id=b_label, kind="pPr")
        ok = False
    return ok


def _finish_part(rep, part, b_root, r_root, first_unplanned: int) -> None:
    """Shared tail: tables, sections, canonical; and the per-check status."""
    mine = rep.unplanned[first_unplanned:]
    text_bad = [u for u in mine if u["check"] == "revert_text"]
    fmt_bad = [u for u in mine if u["check"] == "revert_formatting"]
    struct_bad = [u for u in mine if u["check"] == "revert_structure"]
    rep.add(
        "revert_text",
        "FAIL" if text_bad else "PASS",
        part,
        _where(text_bad) or "text equal after revert",
    )
    rep.add(
        "revert_formatting",
        "FAIL" if fmt_bad else "PASS",
        part,
        _where(fmt_bad) or "per-character formatting equal after revert",
    )
    tables = _tables(b_root) == _tables(r_root)
    sects = _sections(b_root) == _sections(r_root)
    if not tables:
        rep.unplanned_at("revert_structure", part, None, kind="tables")
    if not sects:
        rep.unplanned_at("revert_structure", part, None, kind="sections")
    struct_ok = not struct_bad and tables and sects
    rep.add(
        "revert_structure",
        "PASS" if struct_ok else "FAIL",
        part,
        "pPr/numbering %s, tables %s, sections %s"
        % (
            "equal" if not struct_bad else "differ at " + _where(struct_bad),
            "equal" if tables else "differ",
            "equal" if sects else "differ",
        ),
    )
    from coquill_engine.word import ox

    strict = ox.c14n(T.merge_split_runs(b_root)) == ox.c14n(T.merge_split_runs(r_root))
    if strict:
        rep.add(
            "canonical_xml",
            "PASS",
            part,
            "canonical XML identical after merging split runs",
        )
        return
    lenient = ox.c14n(T.merge_split_runs(b_root, True)) == ox.c14n(
        T.merge_split_runs(r_root, True)
    )
    if lenient:
        rep.add(
            "canonical_xml", "WARN", part, "differs only in rsid/proofErr (invisible)"
        )
        return
    where = _canonical_where(b_root, r_root)
    rep.add(
        "canonical_xml",
        "FAIL",
        part,
        "canonical XML differs" + (" at " + where if where else ""),
    )
    rep.unplanned_at("canonical_xml", part, None, kind="xml", found=where)


def _where(items) -> str:
    return ", ".join(
        "¶%s" % u["paragraph"] if u.get("paragraph") is not None else str(u.get("kind"))
        for u in items[:8]
    )


def _canonical_where(b_root, r_root) -> str:
    from coquill_engine.word import ox

    bp, rp = T.paragraphs(b_root), T.paragraphs(r_root)
    bad = [
        "¶%d" % i
        for i, (x, y) in enumerate(zip(bp, rp))
        if ox.c14n(T.merge_split_runs(x)) != ox.c14n(T.merge_split_runs(y))
    ]
    return ", ".join(bad[:8])


# --- redline form -------------------------------------------------------------------


def _mark_change(p, kind: str, author: str):
    ppr = p.find(q("w:pPr"))
    rpr = ppr.find(q("w:rPr")) if ppr is not None else None
    if rpr is None:
        return None
    for el in rpr.findall(q("w:" + kind)):
        if _is_coquill(el, author):
            return el
    return None


def _row_inserted(tr, author: str) -> bool:
    trpr = tr.find(q("w:trPr"))
    return trpr is not None and any(
        _is_coquill(x, author) for x in trpr.findall(q("w:ins"))
    )


def _inserted_paragraph(p, author: str) -> bool:
    if _mark_change(p, "ins", author) is not None:
        return True
    for a in p.iterancestors():
        if ln(a) == "tr" and _row_inserted(a, author):
            return True
    return False


def _found_items(t_root, author: str) -> list[tuple]:
    items: list[tuple] = []
    base_idx = 0
    seen_rows: set[int] = set()
    for p in T.paragraphs(t_root):
        if _inserted_paragraph(p, author):
            row = next((a for a in p.iterancestors() if ln(a) == "tr"), None)
            if row is not None and _row_inserted(row, author):
                if id(row) not in seen_rows:
                    seen_rows.add(id(row))
                    first = next(row.iter(q("w:p")))
                    items.append(
                        ("ins_row", base_idx, T.para_text(first, T.accepted_view))
                    )
            else:
                items.append(("ins_para", base_idx, T.para_text(p, T.accepted_view)))
            continue
        if _mark_change(p, "del", author) is not None:
            items.append(("del_para", base_idx, T.para_text(p, T.base_view)))
            base_idx += 1
            continue
        kids = list(p)
        i = 0
        while i < len(kids):
            k = kids[i]
            if ln(k) == "del" and _is_coquill(k, author):
                lit = "".join(t.text or "" for t in k.iter(q("w:delText")))
                nxt = kids[i + 1] if i + 1 < len(kids) else None
                if nxt is not None and ln(nxt) == "ins" and _is_coquill(nxt, author):
                    tag = "".join(t.text or "" for t in nxt.iter(q("w:t")))
                    items.append((base_idx, lit, tag))
                    i += 2
                    continue
                items.append((base_idx, lit, ""))
            elif ln(k) == "ins" and _is_coquill(k, author):
                items.append(
                    (base_idx, "", "".join(t.text or "" for t in k.iter(q("w:t"))))
                )
            i += 1
        base_idx += 1
    return items


def _stray_coquill(t_root, author: str) -> list[str]:
    """CoQuill-authored change elements the inventory does not model."""
    out = []
    for kind in T.TRACKED_KINDS:
        if kind in ("ins", "del"):
            continue
        for el in t_root.iter(q("w:" + kind)):
            if _is_coquill(el, author):
                out.append(kind)
    for kind in ("ins", "del"):
        for el in t_root.iter(q("w:" + kind)):
            if not _is_coquill(el, author):
                continue
            parent = el.getparent()
            if ln(parent) in ("p", "rPr", "trPr"):
                continue
            out.append("%s inside <%s>" % (kind, ln(parent)))
    return out


def _reject(t_root, b_root, author: str):
    root = copy.deepcopy(t_root)
    for tr in list(root.iter(q("w:tr"))):
        if _row_inserted(tr, author):
            tr.getparent().remove(tr)
    for p in list(root.iter(q("w:p"))):
        if _mark_change(p, "ins", author) is not None and p.getparent() is not None:
            p.getparent().remove(p)
    for el in list(root.iter(q("w:ins"))):
        if _is_coquill(el, author) and ln(el.getparent()) == "p":
            el.getparent().remove(el)
    for el in list(root.iter(q("w:del"))):
        if not _is_coquill(el, author):
            continue
        parent = el.getparent()
        if ln(parent) == "rPr":
            _drop_marker(el)
            continue
        i = parent.index(el)
        for c in reversed(list(el)):
            for t in c.iter(q("w:delText")):
                t.tag = q("w:t")
            parent.insert(i, c)
        parent.remove(el)
    for el in list(root.iter(q("w:del"))):
        if _is_coquill(el, author):
            _drop_marker(el)
    for tr in root.iter(q("w:tr")):
        trpr = tr.find(q("w:trPr"))
        if trpr is not None:
            for x in trpr.findall(q("w:del")):
                if _is_coquill(x, author):
                    _drop_marker(x)
    base_ids = {
        el.get(q("w:id"))
        for el in b_root.iter(
            q("w:commentRangeStart"), q("w:commentRangeEnd"), q("w:commentReference")
        )
    }
    for el in list(root.iter(q("w:commentRangeStart"), q("w:commentRangeEnd"))):
        if el.get(q("w:id")) not in base_ids:
            el.getparent().remove(el)
    for el in list(root.iter(q("w:commentReference"))):
        if el.get(q("w:id")) not in base_ids:
            r = el.getparent()
            r.remove(el)
            if all(c.tag == q("w:rPr") for c in r):
                r.getparent().remove(r)
    return root


def _drop_marker(el) -> None:
    parent = el.getparent()
    parent.remove(el)
    # an rPr/pPr/trPr that CoQuill created only to hold the marker
    while (
        parent is not None and ln(parent) in ("rPr", "pPr", "trPr") and len(parent) == 0
    ):
        grand = parent.getparent()
        grand.remove(parent)
        parent = grand


def _redline_part(rep, part, b_root, t_root, entries, author) -> None:
    start = len(rep.unplanned)
    # accept safety
    trapped = [
        ln(m)
        for d in t_root.iter(q("w:del"))
        if _is_coquill(d, author)
        for m in d.iter(*[q("w:" + n) for n in T.RANGE_MARKERS])
    ]
    rep.add(
        "accept_safety",
        "FAIL" if trapped else "PASS",
        part,
        "range markers inside CoQuill deletions (lost on accept): %s"
        % (trapped or "none"),
    )
    for m in trapped:
        rep.unplanned_at("accept_safety", part, None, kind=m)
    # inventory
    found = _found_items(t_root, author)
    expected = _expected_items(entries, b_root)
    _inventory(rep, part, found, expected, _stray_coquill(t_root, author))
    # revert and compare
    r_root = _reject(t_root, b_root, author)
    _compare_all(rep, part, b_root, r_root, start)


def _inventory(rep, part, found, expected, stray) -> None:
    want = [it for it, _ in expected]
    rows = {}
    for it, rid in expected:
        rows.setdefault(it, []).append(rid)
    left = list(want)
    unplanned = []
    for it in found:
        if it in left:
            left.remove(it)
        else:
            unplanned.append(it)
    for it in unplanned:
        idx = it[1] if isinstance(it[0], str) else it[0]
        rep.unplanned_at(
            "inventory_matches_plan",
            part,
            idx,
            kind=it[0] if isinstance(it[0], str) else "change",
            found=list(it),
        )
    for it in left:
        rep.missing.extend(rows.get(it, []))
    for s in stray:
        rep.unplanned_at("inventory_matches_plan", part, None, kind=s)
    bad = unplanned or left or stray
    rep.add(
        "inventory_matches_plan",
        "FAIL" if bad else "PASS",
        part,
        "%d change(s) found, %d planned; unplanned %d, missing %d%s"
        % (
            len(found),
            len(want),
            len(unplanned),
            len(left),
            ("; stray: %s" % stray) if stray else "",
        ),
    )


def _compare_all(rep, part, b_root, r_root, start) -> None:
    bp, rp = T.paragraphs(b_root), T.paragraphs(r_root)
    if len(bp) != len(rp):
        _align_report(rep, part, bp, rp)
    else:
        for i, (x, y) in enumerate(zip(bp, rp)):
            _compare_paragraph(rep, part, i, x, y, i)
    _finish_part(rep, part, b_root, r_root, start)


def _align_report(rep, part, bp, rp) -> None:
    a = [T.para_text(p, T.all_view) for p in bp]
    b = [T.para_text(p, T.all_view) for p in rp]
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                _compare_paragraph(rep, part, i1 + k, bp[i1 + k], rp[j1 + k], i1 + k)
            continue
        rep.unplanned_at(
            "revert_text",
            part,
            i1,
            kind="paragraphs " + tag,
            expected="\n".join(a[i1:i2]),
            found="\n".join(b[j1:j2]),
        )


# --- template form -------------------------------------------------------------------


def _template_part(rep, part, b_root, t_root, entries) -> None:
    start = len(rep.unplanned)
    rep.add(
        "accept_safety", "PASS", part, "template form: no tracked changes to accept"
    )
    bp = T.paragraphs(b_root)
    tp = T.paragraphs(t_root)
    rows = _row_paras(b_root)
    before: dict[int, list] = {}
    after: dict[int, list] = {}
    removed: dict[int, str] = {}
    inline: dict[int, list] = {}
    for e, idx, end in entries:
        if e.block in ("p", "tr"):
            if e.op in ("remove_alternative", "remove_scaffolding"):
                for i in range(idx, end + 1):
                    removed[i] = e.row_id
                continue
            close = T.closing_tag(e.tag) if e.op != "insert_control" else None
            if e.block == "p":
                before.setdefault(idx, []).append(("p", e.tag, 1, e.row_id))
                if close:
                    after.setdefault(end, []).append(("p", close, 1, e.row_id))
            else:
                tr, first, _last = rows.get(id(bp[idx]), (None, idx, idx))
                ncell = len(tr.findall(q("w:tc"))) if tr is not None else 1
                before.setdefault(first, []).append(("tr", e.tag, ncell, e.row_id))
                if close:
                    tr2, _f, last = rows.get(id(bp[end]), (None, end, end))
                    n2 = len(tr2.findall(q("w:tc"))) if tr2 is not None else 1
                    after.setdefault(last, []).append(("tr", close, n2, e.row_id))
        else:
            inline.setdefault(idx, []).append(e)
    # expected sequence of template paragraphs
    seq: list[tuple] = []
    for i in range(len(bp)):
        for kind, text, n, rid in sorted(before.get(i, []), key=lambda x: x[0] != "tr"):
            seq.append(("ctrl", text, rid, kind))
            seq.extend(("ctrl_blank", "", rid, kind) for _ in range(n - 1))
        if i not in removed:
            seq.append(("base", i))
        for kind, text, n, rid in sorted(after.get(i, []), key=lambda x: x[0] == "tr"):
            seq.append(("ctrl", text, rid, kind))
            seq.extend(("ctrl_blank", "", rid, kind) for _ in range(n - 1))
    # inventory: expected text per planned paragraph
    expected_text: dict[int, str] = {}
    for i, es in inline.items():
        text = es[0].expected_paragraph_text
        if T.para_text(bp[i]) != text:
            rep.unplanned_at(
                "inventory_matches_plan",
                part,
                i,
                kind="plan does not match base",
                expected=text,
                found=T.para_text(bp[i]),
            )
            rep.missing.extend(e.row_id for e in es)
            continue
        for e in sorted(es, key=lambda x: (-x.span[0], -x.span[1])):
            text = T.string_apply(text, e)
        expected_text[i] = text
    inv_start = len(rep.unplanned)
    if len(seq) != len(tp):
        texts = []
        for item in seq:
            texts.append(
                item[1]
                if item[0] != "base"
                else expected_text.get(item[1], T.para_text(bp[item[1]], T.all_view))
            )
        got = [T.para_text(p, T.all_view) for p in tp]
        sm = difflib.SequenceMatcher(a=texts, b=got, autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag != "equal":
                rep.unplanned_at(
                    "inventory_matches_plan",
                    part,
                    j1,
                    kind="paragraphs " + tag,
                    expected="\n".join(texts[i1:i2]),
                    found="\n".join(got[j1:j2]),
                )
        rep.add(
            "inventory_matches_plan",
            "FAIL",
            part,
            "template has %d paragraphs; the plan gives %d" % (len(tp), len(seq)),
        )
        _finish_part(rep, part, b_root, t_root, start)
        return
    ctrl_elems = []
    for item, p in zip(seq, tp):
        if item[0] in ("ctrl", "ctrl_blank"):
            got = T.para_text(p, T.all_view)
            if got != item[1]:
                rep.unplanned_at(
                    "inventory_matches_plan",
                    part,
                    None,
                    kind="control",
                    expected=item[1],
                    found=got,
                )
                rep.missing.append(item[2])
            ctrl_elems.append((p, item[3]))
            continue
        i = item[1]
        if i in expected_text:
            _check_planned(rep, part, i, bp[i], p, expected_text[i], inline[i])
        else:
            _compare_paragraph(rep, part, i, bp[i], p, i)
    bad_inv = rep.unplanned[inv_start:]
    inv_bad = [u for u in bad_inv if u["check"] == "inventory_matches_plan"]
    rep.add(
        "inventory_matches_plan",
        "FAIL" if inv_bad else "PASS",
        part,
        "%d planned paragraph(s), %d control paragraph(s)%s"
        % (
            len(expected_text),
            len(ctrl_elems),
            "; mismatched %d" % len(inv_bad) if inv_bad else "",
        ),
    )
    # skeleton: set aside planned, control and removed paragraphs, then compare
    b_sk = copy.deepcopy(b_root)
    t_sk = copy.deepcopy(t_root)
    b_ps = T.paragraphs(b_sk)
    t_ps = T.paragraphs(t_sk)
    for i in expected_text:
        _blank(b_ps[i])
    removed_b = [b_ps[i] for i in removed]
    ctrl_t, ctrl_rows = [], []
    for item, p in zip(seq, t_ps):
        if item[0] == "base":
            if item[1] in expected_text:
                _blank(p)
        elif item[3] == "tr":
            row = next((a for a in p.iterancestors() if ln(a) == "tr"), None)
            if row is not None and row not in ctrl_rows:
                ctrl_rows.append(row)
        else:
            ctrl_t.append(p)
    for el in removed_b + ctrl_t + ctrl_rows:
        if el.getparent() is not None:
            el.getparent().remove(el)
    _finish_part(rep, part, b_sk, t_sk, start)


def _blank(p) -> None:
    """Replace a set-aside paragraph by an empty placeholder (keeps cells valid)."""
    for c in list(p):
        p.remove(c)
    for a in list(p.attrib):
        del p.attrib[a]


def _check_planned(rep, part, i, bp, tp, expected: str, entries) -> None:
    got = T.para_text(tp, T.all_view)
    if got != expected:
        rep.unplanned_at(
            "inventory_matches_plan",
            part,
            i,
            paragraph_id=i,
            expected=expected,
            found=got,
        )
        rep.missing.extend(e.row_id for e in entries)
        return
    # formatting: base per-char formats with each planned edit applied
    b_fmt = [a.rpr for a in T.atoms(bp)]
    t_fmt = [a.rpr for a in T.atoms(tp, T.all_view)]
    want: list = list(b_fmt)
    for e in sorted(entries, key=lambda x: (-x.span[0], -x.span[1])):
        s, en = e.span
        if e.op == "wrap_variable":
            first = b_fmt[s] if s < len(b_fmt) else None
            want[s:en] = [first] * len(e.tag)
        elif e.op in ("remove_alternative", "remove_scaffolding"):
            want[s:en] = []
        elif e.op == "insert_control":
            want[s:s] = [None] * len(e.tag)
        elif e.op == "wrap_condition":
            close = T.closing_tag(e.tag)
            want[en:en] = [None] * len(close)
            want[s:s] = [None] * len(e.tag)
    bad = [k for k, (w, g) in enumerate(zip(want, t_fmt)) if w is not None and w != g]
    if bad or len(want) != len(t_fmt):
        rep.unplanned_at(
            "revert_formatting", part, i, paragraph_id=i, found=got, at=bad[:5]
        )
    if _ppr(bp) != _ppr(tp):
        rep.unplanned_at("revert_structure", part, i, paragraph_id=i, kind="pPr")
