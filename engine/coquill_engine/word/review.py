"""Review copy highlighting (GEN-13). Owner: WP-C2. Uses ``ox``.

The renderer renders a second time with ``mark=True`` wrappers, so every
filled value is enclosed in U+E000 ... U+E001. :func:`highlight_marked` splits
the runs at the sentinels, applies ``w:highlight w:val="yellow"`` to the value
runs and removes the sentinels. Answers can never contain the sentinels
(``values.normalise`` strips them).

The input file is only read; the review copy is written to ``out``. A value
may span several runs (a filter's output, a line break) and, in principle,
several paragraphs, so the "inside a value" state is carried across runs and
paragraphs of a part. Sentinels are stripped from every XML part, including
``docProps/core.xml`` (a marked title), where no highlight is possible.
"""

from __future__ import annotations

import copy
import re
from pathlib import Path

OPEN = ""
CLOSE = ""

# CT_RPr child order (ISO 29500 §17.3.2.28); highlight sits after szCs.
_RPR_ORDER = (
    "rStyle rFonts b bCs i iCs caps smallCaps strike dstrike outline shadow "
    "emboss imprint noProof snapToGrid vanish webHidden color spacing w kern "
    "position sz szCs highlight u effect bdr shd fitText vertAlign rtl cs em "
    "lang eastAsianLayout specVanish oMath"
).split()

_STORY = re.compile(r"^word/(document|header\d*|footer\d*|footnotes|endnotes)\.xml$")


def _set_highlight(run, q) -> None:
    from coquill_engine.word.ox import _etree

    etree = _etree()
    rpr = run.find(q("w:rPr"))
    if rpr is None:
        rpr = etree.Element(q("w:rPr"))
        run.insert(0, rpr)
    for el in rpr.findall(q("w:highlight")):
        rpr.remove(el)
    hl = etree.Element(q("w:highlight"))
    hl.set(q("w:val"), "yellow")
    after = _RPR_ORDER[_RPR_ORDER.index("highlight") + 1 :]
    for i, child in enumerate(rpr):
        name = child.tag.rsplit("}", 1)[-1]
        if name in after:
            rpr.insert(i, hl)
            return
    rpr.append(hl)


def _text_el(q, text: str):
    from coquill_engine.word.ox import _etree

    t = _etree().Element(q("w:t"))
    t.text = text
    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    return t


def _split_run(run, inside: bool, q) -> tuple[list, bool, int]:
    """Return (replacement runs, state after, values opened)."""
    rpr = run.find(q("w:rPr"))
    pieces: list[tuple[bool, object]] = []  # (inside, element)
    opened = 0
    for child in list(run):
        if child.tag == q("w:rPr"):
            continue
        if (
            child.tag == q("w:t")
            and child.text
            and (OPEN in child.text or CLOSE in child.text)
        ):
            buf = ""
            for ch in child.text:
                if ch in (OPEN, CLOSE):
                    if buf:
                        pieces.append((inside, _text_el(q, buf)))
                        buf = ""
                    if ch == OPEN:
                        inside = True
                        opened += 1
                    else:
                        inside = False
                else:
                    buf += ch
            if buf:
                pieces.append((inside, _text_el(q, buf)))
        else:
            pieces.append((inside, child))
    groups: list[tuple[bool, list]] = []
    for flag, el in pieces:
        if groups and groups[-1][0] == flag:
            groups[-1][1].append(el)
        else:
            groups.append((flag, [el]))
    runs = []
    for flag, els in groups:
        new = copy.deepcopy(run)
        for c in list(new):
            new.remove(c)
        if rpr is not None:
            new.append(copy.deepcopy(rpr))
        for el in els:
            new.append(el)
        if flag:
            _set_highlight(new, q)
        runs.append(new)
    return runs, inside, opened


def _run_has_text(run, q) -> bool:
    return any(t.text for t in run.findall(q("w:t")))


def highlight_marked(docx: Path, out: Path) -> int:
    """Returns the number of values highlighted."""
    from coquill_engine.word import ox

    q = ox.q
    pkg = ox.open_package(Path(docx))
    count = 0
    for part in pkg.names():
        if not part.endswith(".xml"):
            continue
        data = pkg.read(part)
        if OPEN.encode() not in data and CLOSE.encode() not in data:
            continue
        root = pkg.xml(part)
        if _STORY.match(part):
            inside = False
            for run in list(root.iter(q("w:r"))):
                marked = any(
                    t.text and (OPEN in t.text or CLOSE in t.text)
                    for t in run.findall(q("w:t"))
                )
                if not marked and not inside:
                    continue
                if not marked and inside:
                    if _run_has_text(run, q) or run.find(q("w:br")) is not None:
                        _set_highlight(run, q)
                    continue
                new, inside, opened = _split_run(run, inside, q)
                count += opened
                parent = run.getparent()
                idx = parent.index(run)
                parent.remove(run)
                for j, r in enumerate(new):
                    parent.insert(idx + j, r)
        # strip any sentinel left anywhere (properties, attributes, text)
        for el in root.iter():
            if el.text and (OPEN in el.text or CLOSE in el.text):
                el.text = el.text.replace(OPEN, "").replace(CLOSE, "")
            if el.tail and (OPEN in el.tail or CLOSE in el.tail):
                el.tail = el.tail.replace(OPEN, "").replace(CLOSE, "")
            for k, v in list(el.attrib.items()):
                if OPEN in v or CLOSE in v:
                    el.set(k, v.replace(OPEN, "").replace(CLOSE, ""))
        pkg.set_xml(part, root)
    pkg.save(Path(out))
    return count
