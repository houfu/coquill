"""Metadata scrub (ENG-18; report 13 item 4). Owner: WP-C2. Uses ``ox``.

Runs on every rendered output (render path) and at freeze (authoring), after
the invariant check. Removes :data:`DEFAULT_SCRUB` (plus overlay
``scrub.remove``, minus ``scrub.keep``); reports :data:`REPORT_ONLY` items.

Item names: ``core:<element>`` and ``app:<element>`` name the element in
``docProps/core.xml`` / ``app.xml``. docxtpl/python-docx property names are
accepted as aliases (``core:author`` = ``core:creator``, ``core:comments`` =
``core:description``, ``core:last_modified_by`` = ``core:lastModifiedBy``),
so ``tagged_properties`` taken from ``schema.reader.RENDERED_PROPERTIES``
protects the right element. ``remove`` may also name ``custom:*``,
``custom:<Name>``, ``settings:documentProtection`` and
``settings:writeProtection``.
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_SCRUB = (
    "core:creator",
    "core:lastModifiedBy",
    "core:revision",
    "core:lastPrinted",
    "core:title",
    "core:subject",
    "core:keywords",
    "core:description",
    "core:category",
    "app:Company",
    "app:Manager",
    "app:Template",
    "app:TotalTime",
    "app:HyperlinkBase",
    "settings:attachedTemplate",
    "settings:rsids",
    "settings:mailMerge",
    "part:people.xml",
    "part:comments",
    "part:webSettings.xml",
    "part:glossary",
    "rels:external-non-hyperlink",
    "part:customXml-unbound",
    "custom:*",
)
REPORT_ONLY = (
    "hyperlink-targets",
    "alt-text",
    "hidden-text",
    "embedded-objects",
    "embedded-fonts",
    "settings:documentProtection",
)

ALIASES = {
    "core:author": "core:creator",
    "core:comments": "core:description",
    "core:last_modified_by": "core:lastModifiedBy",
    "core:last_printed": "core:lastPrinted",
    "core:content_status": "core:contentStatus",
}

_CORE_NS = {
    "creator": "dc",
    "title": "dc",
    "subject": "dc",
    "description": "dc",
    "identifier": "dc",
    "language": "dc",
    "lastModifiedBy": "cp",
    "revision": "cp",
    "lastPrinted": "cp",
    "keywords": "cp",
    "category": "cp",
    "contentStatus": "cp",
    "version": "cp",
}

_COMMENT_PARTS = (
    "word/comments.xml",
    "word/commentsExtended.xml",
    "word/commentsIds.xml",
    "word/commentsExtensible.xml",
)
_STORY = re.compile(r"^word/(document|header\d*|footer\d*|footnotes|endnotes)\.xml$")
_DCMI = "http://purl.org/dc/terms/"


def canonical(item: str) -> str:
    return ALIASES.get(item, item)


@dataclass
class ScrubResult:
    removed: list[str] = field(default_factory=list)
    reported: dict[str, str] = field(default_factory=dict)  # item -> value
    refused: list[str] = field(default_factory=list)  # external template targets
    kept: list[str] = field(default_factory=list)  # DEFAULT_SCRUB items not removed


def scrub(
    docx: Path,
    out: Path,
    *,
    keep: list[str] = (),
    remove: list[str] = (),
    tagged_properties: list[str] = (),
) -> ScrubResult:
    """Write a scrubbed copy. ``keep`` (overlay ``scrub.keep``) and
    ``tagged_properties`` (properties that held a tag in the template and now
    hold a rendered value) win over DEFAULT_SCRUB; custom properties read by a
    DOCPROPERTY field are always kept."""
    from coquill_engine.word import ox

    pkg = ox.open_package(Path(docx))
    q = ox.q
    result = ScrubResult()
    protected = {canonical(i) for i in list(keep) + list(tagged_properties)}
    wanted = [canonical(i) for i in DEFAULT_SCRUB] + [canonical(i) for i in remove]
    todo: list[str] = []
    for item in wanted:
        if item in protected:
            if item not in result.kept:
                result.kept.append(item)
        elif item not in todo:
            todo.append(item)

    stories = [n for n in pkg.names() if _STORY.match(n)]
    docprop_names = _docproperty_names(pkg, stories)

    # -- report-only items (gathered before anything is removed) -----------
    _report(pkg, result, stories, docprop_names)

    # -- core / app ----------------------------------------------------------
    for item in todo:
        group, _, name = item.partition(":")
        if group == "core" and pkg.has("docProps/core.xml"):
            prefix = _CORE_NS.get(name, "cp")
            if _remove_children(pkg, "docProps/core.xml", q("%s:%s" % (prefix, name))):
                result.removed.append(item)
        elif group == "app" and pkg.has("docProps/app.xml"):
            if _remove_children(pkg, "docProps/app.xml", q("ep:" + name)):
                result.removed.append(item)

    # -- settings ------------------------------------------------------------
    settings = "word/settings.xml"
    if pkg.has(settings):
        root = pkg.xml(settings)
        for item, local_name in (
            ("settings:attachedTemplate", "attachedTemplate"),
            ("settings:rsids", "rsids"),
            ("settings:mailMerge", "mailMerge"),
            ("settings:documentProtection", "documentProtection"),
            ("settings:writeProtection", "writeProtection"),
        ):
            if item not in todo:
                continue
            for el in list(root.iter(q("w:" + local_name))):
                rids = [el.get(q("r:id"))] + [
                    sub.get(q("r:id")) for sub in el.iter() if sub.get(q("r:id"))
                ]
                if local_name == "attachedTemplate":
                    target = _target(pkg, settings, el.get(q("r:id")))
                    if target and _is_remote(target):
                        result.refused.append(target)
                el.getparent().remove(el)
                pkg.set_xml(settings, root)
                for rid in rids:
                    if rid:
                        pkg.remove_relationship(settings, rid)
                if item not in result.removed:
                    result.removed.append(item)

    # -- parts ---------------------------------------------------------------
    if "part:people.xml" in todo and pkg.has("word/people.xml"):
        pkg.remove("word/people.xml")
        result.removed.append("part:people.xml")
    if "part:comments" in todo and any(pkg.has(p) for p in _COMMENT_PARTS):
        for part in _COMMENT_PARTS:
            pkg.remove(part)
        for part in stories:
            _strip_comment_anchors(pkg, part)
        result.removed.append("part:comments")
    if "part:webSettings.xml" in todo and pkg.has("word/webSettings.xml"):
        pkg.remove("word/webSettings.xml")
        result.removed.append("part:webSettings.xml")
    if "part:glossary" in todo:
        glossary = [n for n in pkg.names() if n.startswith("word/glossary/")]
        for n in glossary:
            if not n.endswith(".rels"):
                pkg.remove(n)
        for n in glossary:
            if pkg.has(n):
                pkg.parts.pop(n)
        if glossary:
            result.removed.append("part:glossary")
    if "part:customXml-unbound" in todo:
        if _remove_unbound_custom_xml(pkg, stories):
            result.removed.append("part:customXml-unbound")
    if "rels:external-non-hyperlink" in todo:
        if _remove_external_rels(pkg):
            result.removed.append("rels:external-non-hyperlink")

    # -- custom properties named in remove -----------------------------------
    custom_items = [i for i in todo if i.startswith("custom:")]
    if custom_items and pkg.has("docProps/custom.xml"):
        root = pkg.xml("docProps/custom.xml")
        for el in list(root):
            name = el.get("name") or ""
            if name in docprop_names or "custom:" + name in protected:
                # read by a DOCPROPERTY field, or kept by the overlay
                if "custom:" + name not in result.kept:
                    result.kept.append("custom:" + name)
                continue
            if "custom:*" in custom_items or "custom:" + name in custom_items:
                root.remove(el)
                pkg.set_xml("docProps/custom.xml", root)
                result.removed.append("custom:" + name)
                result.reported.pop("custom:" + name, None)

    pkg.save(Path(out))
    return result


# --- helpers -----------------------------------------------------------------


def _remove_children(pkg, part: str, tag: str) -> bool:
    root = pkg.xml(part)
    found = [el for el in root if el.tag == tag]
    for el in found:
        root.remove(el)
    if found:
        pkg.set_xml(part, root)
    return bool(found)


def _target(pkg, part: str, rid: str | None) -> str | None:
    if not rid:
        return None
    for rel in pkg.relationships(part):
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


def _strip_comment_anchors(pkg, part: str) -> None:
    from coquill_engine.word.ox import q

    root = pkg.xml(part)
    changed = False
    for tag in ("w:commentRangeStart", "w:commentRangeEnd"):
        for el in list(root.iter(q(tag))):
            el.getparent().remove(el)
            changed = True
    for el in list(root.iter(q("w:commentReference"))):
        run = el.getparent()
        run.remove(el)
        changed = True
        if run.tag == q("w:r") and all(c.tag == q("w:rPr") for c in run):
            run.getparent().remove(run)
    if changed:
        pkg.set_xml(part, root)


def _docproperty_names(pkg, stories: list[str]) -> set[str]:
    from coquill_engine.word.ox import q

    names: set[str] = set()
    for part in stories:
        root = pkg.xml(part)
        instrs = [el.get(q("w:instr")) or "" for el in root.iter(q("w:fldSimple"))]
        instrs.append("".join(el.text or "" for el in root.iter(q("w:instrText"))))
        for instr in instrs:
            for m in re.finditer(r'DOCPROPERTY\s+"?([^"\s\\]+)"?', instr):
                names.add(m.group(1))
    return names


def _bound_store_ids(pkg, stories: list[str]) -> set[str]:
    from coquill_engine.word.ox import q

    ids: set[str] = set()
    for part in stories:
        for el in pkg.xml(part).iter(q("w:dataBinding")):
            sid = el.get(q("w:storeItemID"))
            if sid:
                ids.add(sid.upper())
    return ids


def _remove_unbound_custom_xml(pkg, stories: list[str]) -> bool:
    bound = _bound_store_ids(pkg, stories)
    removed = False
    items = sorted(n for n in pkg.names() if re.match(r"^customXml/item\d+\.xml$", n))
    for item in items:
        props = None
        for rel in pkg.relationships(item):
            if rel.get("Type", "").endswith("/customXmlProps"):
                props = pkg.resolve(item, rel["Target"])
        store_id = None
        if props and pkg.has(props):
            root = pkg.xml(props)
            for k, v in root.attrib.items():
                if k.endswith("itemID"):
                    store_id = v.upper()
        if store_id and store_id in bound:
            continue
        if props:
            pkg.remove(props)
        pkg.remove(item)
        removed = True
    return removed


def _remove_external_rels(pkg) -> bool:
    from coquill_engine.word.ox import NS, REL_HYPERLINK

    removed = False
    for rels in [n for n in pkg.names() if n.endswith(".rels")]:
        for rel in pkg.relationships_of_rels(rels):
            if rel.get("TargetMode") != "External" or rel.get("Type") == REL_HYPERLINK:
                continue
            rid = rel["Id"]
            pkg._remove_rel_in(rels, rid)
            removed = True
            # drop attributes that pointed at it, so nothing dangles
            from coquill_engine.word.ox import _source_of_rels

            source = _source_of_rels(rels)
            if source and pkg.has(source) and source.endswith(".xml"):
                root = pkg.xml(source)
                changed = False
                for el in root.iter():
                    for k, v in list(el.attrib.items()):
                        if v == rid and k.startswith("{%s}" % NS["r"]):
                            del el.attrib[k]
                            changed = True
                if changed:
                    pkg.set_xml(source, root)
    return removed


def _report(pkg, result: ScrubResult, stories: list[str], docprop_names: set[str]):
    from coquill_engine.word.ox import REL_HYPERLINK, q

    if pkg.has("docProps/custom.xml"):
        for el in pkg.xml("docProps/custom.xml"):
            name = el.get("name") or ""
            value = "".join(t for t in el.itertext()).strip()
            suffix = (
                " (read by a DOCPROPERTY field; kept)" if name in docprop_names else ""
            )
            result.reported["custom:" + name] = value + suffix
    targets = []
    for part in stories:
        for rel in pkg.relationships(part):
            if rel.get("Type") == REL_HYPERLINK and rel.get("TargetMode") == "External":
                targets.append(rel.get("Target", ""))
    if targets:
        result.reported["hyperlink-targets"] = "; ".join(sorted(set(targets)))
    alts, hidden = [], []
    for part in stories:
        root = pkg.xml(part)
        for el in root.iter(q("wp:docPr")):
            for attr in ("descr", "title"):
                if el.get(attr):
                    alts.append(el.get(attr))
        for r in root.iter(q("w:r")):
            rpr = r.find(q("w:rPr"))
            if rpr is None:
                continue
            v = rpr.find(q("w:vanish"))
            if v is None or v.get(q("w:val"), "1") in ("0", "false"):
                continue
            hidden.append("".join(t.text or "" for t in r.iter(q("w:t"))))
    if alts:
        result.reported["alt-text"] = "; ".join(alts)
    hidden_text = " ".join(h for h in hidden if h.strip())
    if hidden_text:
        result.reported["hidden-text"] = hidden_text
    objs = [n for n in pkg.names() if n.startswith("word/embeddings/")]
    if objs:
        result.reported["embedded-objects"] = ", ".join(objs)
    fonts = [n for n in pkg.names() if n.startswith("word/fonts/")]
    if fonts:
        result.reported["embedded-fonts"] = ", ".join(fonts)
    if pkg.has("word/settings.xml"):
        prot = pkg.xml("word/settings.xml").find(q("w:documentProtection"))
        if prot is not None:
            result.reported["settings:documentProtection"] = prot.get(q("w:edit"), "on")


# --- verification (stdlib) ---------------------------------------------------


def _values(docx: Path) -> dict[str, str]:
    """Every DEFAULT_SCRUB item that still holds something -> its value."""
    from xml.etree import ElementTree as ET

    found: dict[str, str] = {}
    with zipfile.ZipFile(docx) as z:
        names = z.namelist()

        def root(n):
            return ET.fromstring(z.read(n))

        if "docProps/core.xml" in names:
            for el in root("docProps/core.xml"):
                name = el.tag.rsplit("}", 1)[-1]
                if (el.text or "").strip():
                    found["core:" + name] = el.text.strip()
        if "docProps/app.xml" in names:
            for el in root("docProps/app.xml"):
                name = el.tag.rsplit("}", 1)[-1]
                if (el.text or "").strip():
                    found["app:" + name] = el.text.strip()
        if "word/settings.xml" in names:
            s = root("word/settings.xml")
            for name in ("attachedTemplate", "rsids", "mailMerge"):
                el = s.find("{%s}%s" % (_W, name))
                if el is not None:
                    found["settings:" + name] = el.get("{%s}id" % _R) or "present"
        if "docProps/custom.xml" in names:
            for el in root("docProps/custom.xml"):
                name = el.get("name") or ""
                found["custom:" + name] = "".join(el.itertext()).strip()
        if "word/people.xml" in names:
            found["part:people.xml"] = "word/people.xml"
        present = [n for n in _COMMENT_PARTS if n in names]
        if present:
            found["part:comments"] = ", ".join(present)
        if "word/webSettings.xml" in names:
            found["part:webSettings.xml"] = "word/webSettings.xml"
        gl = [n for n in names if n.startswith("word/glossary/")]
        if gl:
            found["part:glossary"] = gl[0]
        ext = []
        for n in names:
            if not n.endswith(".rels"):
                continue
            for rel in root(n):
                if rel.get("TargetMode") == "External" and rel.get("Type") != (
                    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink"
                ):
                    ext.append(rel.get("Target") or "")
        if ext:
            found["rels:external-non-hyperlink"] = "; ".join(ext)
    return found


_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _part_of(item: str) -> str:
    return {
        "core": "docProps/core.xml",
        "app": "docProps/app.xml",
        "custom": "docProps/custom.xml",
        "settings": "word/settings.xml",
    }.get(item.split(":", 1)[0], "[package]")


def _story_of(item: str):
    from coquill_engine.schema.common import Story

    return Story.DOCPROPS if _part_of(item).startswith("docProps") else Story.OTHER


def verify_scrubbed(docx: Path, result: ScrubResult, *, keep: list[str] = ()) -> list:
    """OUT010 emitter: re-read the scrubbed file and report any DEFAULT_SCRUB
    item (not kept) that still holds a value. Called by render.renderer and
    authoring.freeze. Returns ``list[Finding]``.

    Custom properties are scrubbed by default (``custom:*``); each one left
    without being kept is OUT010. Every item kept on purpose that still holds
    a value comes back as a DOC021 note, so nothing is left silently.

    Items in ``result.kept`` (kept because of ``keep`` or ``tagged_properties``
    at scrub time) and in ``keep`` are not reported. ``part:customXml-unbound``
    is not re-verified (binding needs the story parts; ``scrub`` decides it)."""
    from coquill_engine.lint.registry import make
    from coquill_engine.schema.common import SourceLocation, Story

    allowed = {canonical(i) for i in list(keep) + list(result.kept)}
    values = _values(Path(docx))
    findings = []
    checked = [i for i in DEFAULT_SCRUB if i != "custom:*"]
    checked += sorted(k for k in values if k.startswith("custom:"))
    for item in sorted(allowed):
        if item in values:
            # kept on purpose (overlay keep, a rendered tag, a DOCPROPERTY
            # field): reported, never silent
            findings.append(
                make(
                    "DOC021",
                    location=SourceLocation(part=_part_of(item), story=_story_of(item)),
                    subject=item,
                    item=item,
                    value=values[item][:120],
                )
            )
    for item in checked:
        if item in allowed or item not in values:
            continue
        part = _part_of(item)
        findings.append(
            make(
                "OUT010",
                location=SourceLocation(
                    part=part,
                    story=(
                        Story.DOCPROPS if part.startswith("docProps") else Story.OTHER
                    ),
                ),
                subject=item,
                item=item,
                value=values[item][:120],
            )
        )
    return findings
