"""Construct census (AUT-3 S0; ENG-15 refusals). Owner: WP-C2.

Reads with zipfile + ElementTree (no lxml needed), so S0 works wherever the
engine runs. Dispositions and constructs: DESIGN.md §12.2.

Never raises on a bad input file: an unreadable source becomes a report with
a refusing item (``legacy_format`` with a detail) so intake can explain it.

One reading choice: ``data_bound_control`` is reported with disposition
``warn`` and a detail saying tagging inside it is refused. ``refuse`` would
make :attr:`CensusReport.refused` true and reject the whole source, whereas
§12.2 refuses only *tagging* inside such a control (the tagger enforces it).
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from coquill_engine.schema.authoring import CensusItem, CensusReport
from coquill_engine.schema.common import SourceLocation
from coquill_engine.word.text import (
    W_NS,
    all_paragraphs,
    local,
    paragraph_text,
    parse,
    story_parts,
    wq,
)

CFB_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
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
DATE_FIELDS = ("DATE", "TIME", "SAVEDATE", "PRINTDATE")
_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_R_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
_M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
_DMS_NAME = re.compile(
    r"docid|doc_id|docnumber|matter|client|imanage|netdoc|worksite|_dlc_|"
    r"contenttypeid|sharepoint|filesite|opentext|dms",
    re.I,
)
_INSTRUCTION = re.compile(
    r"ignore (?:all |any )?(?:previous|prior|above) (?:instructions|prompts)"
    r"|disregard (?:all |any )?(?:previous|prior|above)"
    r"|you are (?:an? |the )?(?:ai|assistant|language model|chatbot|claude|chatgpt)\b"
    r"|as an ai\b|system prompt|\bassistant:\s|\bdo not (?:tell|inform) the user\b"
    r"|\b(?:claude|chatgpt|copilot)\b,? (?:please|must|should)",
    re.I,
)
_MANUAL_NUMBER = re.compile(
    r"^\s*(?:\d+(?:\.\d+)*\.?|\([a-z0-9]{1,4}\)|[a-z]\))\s+\S", re.I
)


def _item(items, construct, disposition, count=1, locations=None, detail=None):
    items.append(
        CensusItem(
            construct=construct,
            disposition=disposition,
            count=count,
            locations=list(locations or [])[:20],
            detail=detail,
        )
    )


def _sniff(data: bytes) -> str:
    if data.startswith(CFB_MAGIC):
        if "EncryptedPackage".encode("utf-16-le") in data:
            return "encrypted"
        return "doc"
    if data.lstrip()[:5] == b"{\\rtf":
        return "rtf"
    if data[:4] == b"PK\x03\x04":
        return "zip"
    return "other"


def census(path: Path, *, source_id: str) -> CensusReport:
    path = Path(path)
    items: list[CensusItem] = []
    try:
        data = path.read_bytes()
    except OSError as exc:
        report = CensusReport(source_id=source_id, format="other")
        _item(report.items, "legacy_format", "refuse", detail="unreadable: %s" % exc)
        return report
    kind = _sniff(data)
    if kind == "encrypted":
        report = CensusReport(source_id=source_id, format="encrypted")
        _item(report.items, "encrypted", "refuse", detail="password-protected (SRC001)")
        return report
    if kind in ("doc", "rtf"):
        report = CensusReport(source_id=source_id, format=kind)
        _item(report.items, "legacy_format", "refuse", detail=".%s (SRC002)" % kind)
        return report
    if kind != "zip":
        report = CensusReport(source_id=source_id, format="other")
        _item(report.items, "legacy_format", "refuse", detail="not a Word document")
        return report
    try:
        with zipfile.ZipFile(path) as z:
            return _census_zip(z, source_id)
    except (zipfile.BadZipFile, ET.ParseError, KeyError, ValueError) as exc:
        report = CensusReport(source_id=source_id, format="other")
        _item(
            report.items,
            "legacy_format",
            "refuse",
            detail="damaged or not a Word package: %s" % exc,
        )
        return report


def _main_type(z: zipfile.ZipFile) -> tuple[str, str]:
    """(main part name, content type)."""
    main = "word/document.xml"
    if "_rels/.rels" in z.namelist():
        for rel in parse(z.read("_rels/.rels")):
            if (rel.get("Type") or "").endswith("/officeDocument"):
                main = (rel.get("Target") or main).lstrip("/")
    ctype = ""
    ct = parse(z.read("[Content_Types].xml"))
    for el in ct:
        if local(el.tag) == "Override" and el.get("PartName") == "/" + main:
            ctype = el.get("ContentType") or ""
    return main, ctype


def _census_zip(z: zipfile.ZipFile, source_id: str) -> CensusReport:
    names = z.namelist()
    main, ctype = _main_type(z)
    if "macroEnabled" in ctype or "vbaProject.bin" in " ".join(names):
        fmt = "docm"
    elif "template.main" in ctype:
        fmt = "dotx"
    elif "document.main" in ctype:
        fmt = "docx"
    else:
        fmt = "other"
    report = CensusReport(source_id=source_id, format=fmt)
    items = report.items
    if fmt == "docm":
        _item(items, "macro_enabled", "refuse", detail="macro-enabled (.docm/.dotm)")
    elif fmt == "dotx":
        _item(
            items, "template_format", "handle", detail="content type swapped to .docx"
        )
    elif fmt == "other":
        _item(items, "legacy_format", "refuse", detail="main part type %r" % ctype)
        return report
    if main not in names:
        _item(items, "legacy_format", "refuse", detail="no main document part")
        return report

    parts = story_parts(names, comments=True)
    roots = {p: parse(z.read(p)) for p in parts}

    def loc(part: str, idx: int | None = None, excerpt: str | None = None):
        from coquill_engine.word.parts import story_of

        return SourceLocation(
            part=part,
            story=story_of(part),
            paragraph=idx,
            excerpt=excerpt,
            source_id=source_id,
        )

    # paragraph index per element, per part
    para_index: dict[str, dict[int, int]] = {}
    for part, root in roots.items():
        para_index[part] = {}
        for i, p in enumerate(all_paragraphs(root)):
            for el in p.iter():
                para_index[part].setdefault(id(el), i)

    def where(part: str, el: ET.Element) -> SourceLocation:
        return loc(part, para_index[part].get(id(el)))

    counts: dict[str, int] = {}

    # settings
    settings = (
        parse(z.read("word/settings.xml")) if "word/settings.xml" in names else None
    )
    if settings is not None:
        prot = settings.find(wq("documentProtection"))
        if prot is not None and prot.get(wq("enforcement"), "0") in ("1", "true", "on"):
            _item(
                items,
                "editing_restriction",
                "warn",
                detail="editing restricted (%s)" % prot.get(wq("edit"), "?"),
            )
        if settings.find(wq("evenAndOddHeaders")) is not None:
            _item(items, "even_odd_headers", "handle")
        for cs in settings.iter(wq("compatSetting")):
            if cs.get(wq("name")) == "compatibilityMode":
                try:
                    mode = int(cs.get(wq("val"), "15"))
                except ValueError:
                    mode = 0
                if mode < 15:
                    _item(
                        items,
                        "compat_mode",
                        "note",
                        detail="compatibility mode %d" % mode,
                    )
        att = settings.find(wq("attachedTemplate"))
        if att is not None:
            target = _rel_target(z, "word/_rels/settings.xml.rels", att.get(_R_ID))
            if target and _is_remote(target):
                _item(items, "external_template", "refuse", detail=target)

    # tracked changes, every kind
    for kind in TRACKED_KINDS:
        locs = []
        for part, root in roots.items():
            for el in root.iter(wq(kind)):
                locs.append(where(part, el))
        if locs:
            counts["tracked_changes"] = counts.get("tracked_changes", 0) + len(locs)
            _item(items, "tracked_change:" + kind, "refuse", len(locs), locs)

    # comments
    if "word/comments.xml" in roots:
        n = sum(1 for el in roots["word/comments.xml"] if el.tag == wq("comment"))
        counts["comments"] = n
        if n:
            _item(items, "comments", "warn", n, [loc("word/comments.xml")])
    # notes
    for kind, construct, disp in (
        ("endnote", "endnotes", "note"),
        ("footnote", "footnotes", "handle"),
    ):
        part = "word/%ss.xml" % kind
        if part in roots:
            notes = [
                el
                for el in roots[part]
                if el.tag == wq(kind) and el.get(wq("type")) is None
            ]
            counts[construct] = len(notes)
            if notes:
                _item(items, construct, disp, len(notes), [loc(part)])

    # walk story parts
    textboxes = controls = bound = bookmarks = refs = 0
    tb_locs, cc_locs, db_locs, bm_locs, hid_locs, mc_locs = [], [], [], [], [], []
    hidden_sample = ""
    merged = 0
    fields: dict[str, list[SourceLocation]] = {}
    objects: dict[str, list[SourceLocation]] = {}
    sections = 0
    title_page = 0
    for part, root in roots.items():
        for el in root.iter():
            tag = el.tag
            lt = local(tag)
            if tag == wq("txbxContent"):
                textboxes += 1
                tb_locs.append(where(part, el))
            elif tag == wq("sdt"):
                pr = el.find(wq("sdtPr"))
                if pr is not None and pr.find(wq("dataBinding")) is not None:
                    bound += 1
                    db_locs.append(where(part, el))
                else:
                    controls += 1
                    cc_locs.append(where(part, el))
            elif tag == wq("bookmarkStart"):
                name = el.get(wq("name")) or ""
                if name == "_GoBack":
                    continue
                bookmarks += 1
                if name.startswith("_Ref"):
                    refs += 1
                bm_locs.append(where(part, el))
            elif tag == wq("vanish") and el.get(wq("val"), "1") not in ("0", "false"):
                hid_locs.append(where(part, el))
            elif tag == wq("gridSpan") and el.get(wq("val"), "1") not in ("1",):
                merged += 1
                mc_locs.append(where(part, el))
            elif tag == wq("vMerge"):
                merged += 1
                mc_locs.append(where(part, el))
            elif tag == wq("fldSimple"):
                _field(fields, el.get(wq("instr"), ""), where(part, el))
            elif tag == wq("sectPr"):
                sections += 1
                if el.find(wq("titlePg")) is not None:
                    title_page += 1
            elif tag == "{%s}oMath" % _M_NS:
                objects.setdefault("equation", []).append(where(part, el))
            elif tag == wq("object") or lt == "OLEObject":
                objects.setdefault("ole_object", []).append(where(part, el))
        # complex fields: instrText joined between begin and separate/end
        instr = None
        for el in root.iter():
            if el.tag == wq("fldChar"):
                t = el.get(wq("fldCharType"))
                if t == "begin":
                    instr = ["", el]
                elif t in ("separate", "end") and instr is not None:
                    _field(fields, instr[0], where(part, instr[1]))
                    instr = None
            elif el.tag == wq("instrText") and instr is not None:
                instr[0] += el.text or ""
        if part == "word/document.xml":
            hidden_sample = _hidden_text(root)
    if textboxes:
        _item(
            items, "textbox", "warn", textboxes, tb_locs, "Word stores text boxes twice"
        )
    if controls:
        _item(items, "content_control", "handle", controls, cc_locs)
    if bound:
        _item(
            items,
            "data_bound_control",
            "warn",
            bound,
            db_locs,
            "tagging refused inside: Word refreshes it from its data binding",
        )
    if bookmarks:
        _item(
            items,
            "bookmark",
            "handle",
            bookmarks,
            bm_locs,
            "%d cross-reference targets (_Ref) are tagging barriers" % refs,
        )
    for ftype in sorted(fields):
        disp = "warn" if ftype in DATE_FIELDS else "handle"
        detail = "Word re-dates it on open" if disp == "warn" else None
        _item(items, "field:" + ftype, disp, len(fields[ftype]), fields[ftype], detail)
    if sections:
        _item(items, "sections", "handle", sections)
    if title_page:
        _item(items, "title_page", "handle", title_page)
    if hid_locs:
        _item(
            items,
            "hidden_text",
            "warn",
            len(hid_locs),
            hid_locs,
            hidden_sample[:80] or None,
        )
    if merged:
        _item(items, "merged_cells", "warn", merged, mc_locs)
    for name in names:
        if (
            name.startswith("word/charts/")
            and name.endswith(".xml")
            and "/_rels/" not in name
        ):
            objects.setdefault("chart", []).append(
                SourceLocation(part=name, story=loc(name).story, source_id=source_id)
            )
        elif name.startswith("word/diagrams/data") and name.endswith(".xml"):
            objects.setdefault("smartart", []).append(
                SourceLocation(part=name, story=loc(name).story, source_id=source_id)
            )
    for construct in ("equation", "ole_object", "chart", "smartart"):
        if construct in objects:
            _item(
                items,
                construct,
                "handle",
                len(objects[construct]),
                objects[construct],
                "passed through; no tags inside",
            )

    # custom / DMS properties
    if "docProps/custom.xml" in names:
        props = [
            el.get("name") or ""
            for el in parse(z.read("docProps/custom.xml"))
            if local(el.tag) == "property"
        ]
        dms = [p for p in props if _DMS_NAME.search(p)]
        other = [p for p in props if p not in dms]
        if other:
            _item(
                items, "custom_properties", "note", len(other), detail=", ".join(other)
            )
        if dms:
            _item(items, "dms_properties", "note", len(dms), detail=", ".join(dms))

    # text layer and instruction-like text
    body = roots[main] if main in roots else roots.get("word/document.xml")
    texts: list[tuple[str, int]] = []
    runs = paras = 0
    numbered_auto = numbered_manual = 0
    straight = curly = 0
    if body is not None:
        for i, p in enumerate(all_paragraphs(body)):
            t = paragraph_text(p)
            texts.append((t, i))
            paras += 1
            runs += sum(1 for _ in p.iter(wq("r")))
            ppr = p.find(wq("pPr"))
            if ppr is not None and ppr.find(wq("numPr")) is not None:
                numbered_auto += 1
            elif _MANUAL_NUMBER.match(t):
                numbered_manual += 1
            straight += t.count('"') + t.count("'")
            curly += sum(t.count(c) for c in "“”‘’")
    chars = sum(len(t.strip()) for t, _ in texts)
    images = 0
    if body is not None:
        images = sum(1 for el in body.iter() if local(el.tag) in ("drawing", "pict"))
    if chars < 20 and images:
        _item(items, "no_text_layer", "refuse", detail="%d characters of text" % chars)
    for part, root in roots.items():
        for i, p in enumerate(all_paragraphs(root)):
            t = paragraph_text(p)
            m = _INSTRUCTION.search(t)
            if m:
                _item(
                    items,
                    "instruction_like_text",
                    "note",
                    1,
                    [loc(part, i, t[:80])],
                    "treated as data (SRC011): %s"
                    % t[max(0, m.start() - 20) : m.end() + 40],
                )

    report.dirtiness = {
        "paragraphs": float(paras),
        "runs_per_paragraph": round(runs / paras, 3) if paras else 0.0,
        "fields": float(sum(len(v) for v in fields.values())),
        "controls": float(controls + bound),
        "bookmarks": float(bookmarks),
        "text_boxes": float(textboxes),
        "tracked_changes": float(counts.get("tracked_changes", 0)),
        "comments": float(counts.get("comments", 0)),
        "automatic_numbering": float(numbered_auto),
        "manual_numbering": float(numbered_manual),
        "quote_mix": round(curly / (curly + straight), 3) if curly + straight else 0.0,
        "footnotes": float(counts.get("footnotes", 0)),
    }
    return report


def _field(fields: dict[str, list[SourceLocation]], instr: str, where: SourceLocation):
    words = instr.split()
    if not words:
        return
    fields.setdefault(words[0].upper(), []).append(where)


def _rel_target(z: zipfile.ZipFile, rels: str, rid: str | None) -> str | None:
    if not rid or rels not in z.namelist():
        return None
    for rel in parse(z.read(rels)):
        if rel.get("Id") == rid:
            return rel.get("Target")
    return None


def _is_remote(target: str) -> bool:
    t = target.strip().lower()
    if t.startswith(("http:", "https:", "ftp:", "\\\\", "//")):
        return True
    if t.startswith("file://"):
        host = t[len("file://") :].split("/", 1)[0]
        return bool(host) and host != "localhost"
    return False


def _hidden_text(root: ET.Element) -> str:
    out = []
    for r in root.iter(wq("r")):
        rpr = r.find(wq("rPr"))
        if rpr is None:
            continue
        v = rpr.find(wq("vanish"))
        if v is None or v.get(wq("val"), "1") in ("0", "false"):
            continue
        out.append("".join(t.text or "" for t in r.iter(wq("t"))))
    return " ".join(s for s in out if s.strip())


__all__ = ["census", "TRACKED_KINDS", "W_NS"]
