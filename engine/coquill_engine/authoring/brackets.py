"""Bracket-shape classification (report 14 item 1). Owner: WP-G. Stdlib only.

Shapes: blank (``[•]``, ``[*]``, ``[insert ...]``, ``____``), default
(``[Singapore]``), alternatives (``[one/three]``, adjacent brackets, ``member[s]``),
optional (whole-clause brackets, "delete as appropriate"), drafting_note
(``[Drafting Note: ...]``), excluded (neutral citations ``[2020] SGCA 1``,
``[sic]``, editorial), unknown. Also words-and-figures pairs and execution blocks.

As built:

* ``classify(text)`` returns, in span order, one ``Signal(kind="bracket")``
  per square-bracket pair (nested pairs too, ``detail.depth``), one
  ``Signal(kind="bracket", shape="alternatives")`` per ``word(s)`` inflection,
  one ``Signal(kind="underscore_blank", shape="blank")`` per run of three or
  more underscores outside brackets, and one ``Signal(kind="drafting_note",
  shape="drafting_note")`` for an unbracketed paragraph that opens with
  "Drafting note:", "Note to draft:", "Guidance:" or "NTD:". ``span`` is
  ``[start, end)`` in ``text`` including the brackets; ``signal.text ==
  text[start:end]``. ``detail`` carries ``content`` and, by shape,
  ``options`` (alternatives), ``group`` (adjacent alternatives share it),
  ``whole_paragraph``, ``delete_as_appropriate``, ``footnote_marker``,
  ``reason`` (excluded) or ``unbalanced``.
* ``words_figures(text)``: ``Signal(kind="words_figures")`` with
  ``detail {words, figures, value, currency, order, consistent}``.
* ``execution_blocks(paragraphs)``: paragraphs are strings or objects with
  ``.text``; returns ``Signal(kind="execution_block")`` whose span is the
  whole paragraph and whose ``detail`` holds ``index`` (position in the list),
  ``block`` (1-based block number) and ``anchor``.
"""

from __future__ import annotations

import re

from coquill_engine.schema.authoring import Signal

# --- brackets ---------------------------------------------------------------

_PLACEHOLDER_CHARS = re.compile(r"^[\s•●◆▪■*_.…xX\-]*$")
_BLANK_LEAD = re.compile(
    r"^(?:insert|enter|specify|state|add|include|complete|fill in|details? of|"
    r"name of|names of|address of|date of|number of|amount of|description of|"
    r"describe|identify|select|choose)\b",
    re.I,
)
_NOTE_LEAD = re.compile(
    r"^(?:drafting\s+note|note\s+to\s+draft(?:sman|er)?|note\s+to\s+(?:user|client)s?|"
    r"guidance(?:\s+note)?|ntd|footnote|explanatory\s+note|practice\s+note)\b",
    re.I,
)
_EDITORIAL = re.compile(
    r"^(?:sic|emphasis\s+(?:added|in\s+original|original|supplied)|"
    r"citations?\s+omitted|footnotes?\s+omitted|internal\s+citations?\s+omitted|"
    r"\.\.\.|…|\.\s\.\s\.)$",
    re.I,
)
_YEAR = re.compile(r"^(?:1[5-9]|20|21)\d{2}$")
# after a [YYYY]: an optional volume then a report or court abbreviation
_CITE_AFTER = re.compile(
    r"^\s+(?:\d{1,3}\s+)?[A-Z][A-Za-z]{0,9}(?:\s*\([A-Za-z]+\))?\s+\d"
)
_PINPOINT = re.compile(r"^\d{1,3}$")
_DELETE_AS = re.compile(
    r"delete\s+(?:as\s+appropriate|whichever\s+is\s+(?:not\s+)?applicable|if\s+not\s+applicable)",
    re.I,
)
_INFLECTION = re.compile(r"(?<=[A-Za-z])\((s|es|ies|ren)\)", re.I)
_UNDERSCORES = re.compile(r"_{3,}")
_UNBRACKETED_NOTE = re.compile(
    r"^\s*(?:drafting\s+note|note\s+to\s+draft(?:sman|er)?|guidance(?:\s+note)?|ntd)\s*[:\-–]",
    re.I,
)


def _pairs(text: str) -> tuple[list[tuple[int, int, int]], list[int]]:
    """Matched ``[``/``]`` pairs as (start, end_exclusive, depth) in start
    order, and the positions of unbalanced brackets."""
    stack: list[int] = []
    pairs: list[tuple[int, int, int]] = []
    unbalanced: list[int] = []
    for i, ch in enumerate(text):
        if ch == "[":
            stack.append(i)
        elif ch == "]":
            if stack:
                start = stack.pop()
                pairs.append((start, i + 1, len(stack)))
            else:
                unbalanced.append(i)
    unbalanced.extend(stack)
    pairs.sort()
    return pairs, sorted(unbalanced)


def _words(s: str) -> list[str]:
    return [w for w in re.split(r"\s+", s.strip()) if w]


def _split_alternatives(content: str) -> list[str] | None:
    """``one/three`` -> [one, three]; None when not slash alternatives."""
    if "/" not in content or "//" in content or "http" in content.lower():
        return None
    if re.search(r"\d\s*/\s*\d", content):  # a date or fraction, 1/2/2026
        return None
    parts = [p.strip() for p in content.split("/")]
    if len(parts) < 2 or any(not p for p in parts):
        return None
    if any(len(_words(p)) > 6 for p in parts):
        return None
    return parts


def _excluded_reason(text: str, start: int, end: int, content: str) -> str | None:
    c = content.strip()
    if _EDITORIAL.match(c):
        return "editorial"
    if _YEAR.match(c) and _CITE_AFTER.match(text[end:]):
        return "citation"
    if _YEAR.match(c) and re.match(r"^\s+\d{0,3}\s*[A-Z]", text[end:]):
        return "citation"
    if _PINPOINT.match(c):
        # paragraph pinpoints: "at [12]" or "[12]-[15]" after a citation
        before = text[max(0, start - 8) : start]
        if re.search(r"(?:at|paras?\.?|\])\s*[-–]?\s*$", before, re.I) or re.match(
            r"^\s*[-–]\s*\[\d", text[end:]
        ):
            return "citation"
    # an editorial alteration: "[t]he", "[A]greement" - one letter fused to a word
    if re.fullmatch(r"[A-Za-z]", c) and re.match(r"[a-z]", text[end : end + 1]):
        return "editorial"
    return None


def _classify_one(text: str, start: int, end: int, depth: int) -> Signal:
    content = text[start + 1 : end - 1]
    c = content.strip()
    detail: dict = {"content": content, "depth": depth}
    whole = text.strip() == text[start:end].strip() or (
        text[:start].strip() == "" and re.fullmatch(r"[\s.;,]*", text[end:]) is not None
    )
    if whole:
        detail["whole_paragraph"] = True
    after = text[end : end + 3]
    if after[:1] and after[:1] in "*†‡":
        detail["footnote_marker"] = after[:1]
    shape: str
    reason = _excluded_reason(text, start, end, content)
    if reason is not None:
        shape = "excluded"
        detail["reason"] = reason
    elif _NOTE_LEAD.match(c):
        shape = "drafting_note"
    elif not c or _PLACEHOLDER_CHARS.match(c):
        shape = "blank"
    elif _BLANK_LEAD.match(c):
        shape = "blank"
    elif start > 0 and text[start - 1].isalpha() and re.fullmatch(r"[a-z]{1,3}", c):
        # member[s], arbitrator[s]: an inflection inside a word
        shape = "alternatives"
        m = re.search(r"[A-Za-z]+$", text[:start])
        stem = m.group(0) if m else ""
        detail["options"] = [stem, stem + c]
        detail["inline"] = True
    elif (opts := _split_alternatives(c)) is not None and len(_words(c)) <= 12:
        shape = "alternatives"
        detail["options"] = opts
    else:
        words = _words(c)
        long = len(words) > 8 or re.search(r"[.;:]\s*$", c) is not None
        if long or whole and len(words) > 3:
            shape = "optional"
        elif c[0].islower() and len(words) <= 8:
            # "[start date]", "[name]": a description of what goes here
            shape = "blank"
        elif (c[0].isupper() or c[0].isdigit()) and len(words) <= 6:
            shape = "default"
        else:
            shape = "unknown"
    near = text[end : end + 60]
    m = _DELETE_AS.search(near)
    if m and shape in ("default", "unknown", "optional", "alternatives", "blank"):
        detail["delete_as_appropriate"] = [end + m.start(), end + m.end()]
        if shape != "alternatives":
            shape = "optional"
    return Signal(
        kind="bracket",
        span=[start, end],
        text=text[start:end],
        shape=shape,
        detail=detail,
    )


def classify(text: str) -> list:
    """-> list[schema.authoring.Signal] with ``shape`` set."""
    signals: list[Signal] = []
    pairs, unbalanced = _pairs(text)
    for start, end, depth in pairs:
        signals.append(_classify_one(text, start, end, depth))
    # adjacent alternatives: "[a sole arbitrator] [three arbitrators]", "[A] or [B]"
    top = [s for s in signals if s.detail.get("depth") == 0]
    group = 0
    i = 0
    while i < len(top) - 1:
        j = i
        while j < len(top) - 1:
            gap = text[top[j].span[1] : top[j + 1].span[0]]
            if (
                re.fullmatch(r"\s*(?:or|/)?\s*", gap, re.I)
                and top[j].shape
                not in (
                    "excluded",
                    "drafting_note",
                )
                and top[j + 1].shape not in ("excluded", "drafting_note")
            ):
                j += 1
            else:
                break
        if j > i:
            group += 1
            members = top[i : j + 1]
            options = [m.detail["content"].strip() for m in members]
            for m in members:
                m.shape = "alternatives"
                m.detail["group"] = group
                m.detail["options"] = options
                m.detail.pop("whole_paragraph", None)
            i = j + 1
        else:
            i += 1
    for pos in unbalanced:
        signals.append(
            Signal(
                kind="bracket",
                span=[pos, pos + 1],
                text=text[pos],
                shape="unknown",
                detail={"unbalanced": True, "content": ""},
            )
        )
    # word(s) inflections
    for m in _INFLECTION.finditer(text):
        stem_m = re.search(r"[A-Za-z]+$", text[: m.start()])
        stem = stem_m.group(0) if stem_m else ""
        signals.append(
            Signal(
                kind="bracket",
                span=[m.start(), m.end()],
                text=m.group(0),
                shape="alternatives",
                detail={
                    "content": m.group(1),
                    "inline": True,
                    "parenthesis": True,
                    "options": [stem, stem + m.group(1)],
                },
            )
        )
    # underscore runs outside brackets
    inside = [(s.span[0], s.span[1]) for s in signals if s.kind == "bracket"]
    for m in _UNDERSCORES.finditer(text):
        if any(a <= m.start() and m.end() <= b for a, b in inside):
            continue
        signals.append(
            Signal(
                kind="underscore_blank",
                span=[m.start(), m.end()],
                text=m.group(0),
                shape="blank",
                detail={"length": m.end() - m.start()},
            )
        )
    m = _UNBRACKETED_NOTE.match(text)
    if m and not text.lstrip().startswith("["):
        lead = len(text) - len(text.lstrip())
        signals.append(
            Signal(
                kind="drafting_note",
                span=[lead, len(text.rstrip())],
                text=text[lead : len(text.rstrip())],
                shape="drafting_note",
                detail={"content": text.strip()},
            )
        )
    signals.sort(key=lambda s: (s.span[0], -s.span[1], s.kind))
    return signals


# --- words and figures -------------------------------------------------------

_UNITS = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}
_SCALES = {"hundred": 100, "thousand": 1000, "million": 10**6, "billion": 10**9}
_NUMWORD = r"(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|billion)"
_WORDS_RUN = rf"{_NUMWORD}(?:(?:[\s-]+|\s+and\s+){_NUMWORD})*"
_CURRENCY = r"(?-i:[A-Z]{3}|S\$|US\$|A\$|HK\$|\$|£|€|¥)"
_FIG = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"

# "thirty (30) days", "Thirty Thousand (30,000)"
_WORDS_FIRST = re.compile(
    rf"\b({_WORDS_RUN})\s*\(\s*({_CURRENCY}\s?)?({_FIG})\s*\)", re.I
)
# "SGD 48,000 (Singapore Dollars forty-eight thousand)", "30 (thirty) days"
_FIGURES_FIRST = re.compile(
    rf"({_CURRENCY}\s?)?\b({_FIG})\s*\(\s*([^()]*?\b{_WORDS_RUN}\b[^()]*?)\s*\)", re.I
)


def words_to_number(words: str) -> int | None:
    total = current = 0
    seen = False
    for w in re.split(r"[\s-]+", words.lower()):
        if not w or w == "and":
            continue
        if w in _UNITS:
            current += _UNITS[w]
            seen = True
        elif w == "hundred":
            current = (current or 1) * 100
            seen = True
        elif w in _SCALES:
            total += (current or 1) * _SCALES[w]
            current = 0
            seen = True
        else:
            return None
    return total + current if seen else None


def _fig_value(fig: str) -> float:
    return float(fig.replace(",", ""))


def words_figures(text: str) -> list:
    """``thirty (30) days``, ``SGD 48,000 (... forty-eight thousand)`` -> Signals."""
    out: list[Signal] = []
    taken: list[tuple[int, int]] = []
    for m in _FIGURES_FIRST.finditer(text):
        inner = m.group(3)
        wm = re.search(rf"\b{_WORDS_RUN}\b", inner, re.I)
        if wm is None:
            continue
        value = words_to_number(wm.group(0))
        if value is None:
            continue
        currency = (m.group(1) or "").strip() or None
        words_currency = inner[: wm.start()].strip() or None
        fig = m.group(2)
        out.append(
            Signal(
                kind="words_figures",
                span=[m.start(), m.end()],
                text=m.group(0),
                detail={
                    "order": "figures_first",
                    "figures": fig,
                    "words": wm.group(0),
                    "value": value,
                    "currency": currency,
                    "words_currency": words_currency,
                    "consistent": _fig_value(fig) == value,
                },
            )
        )
        taken.append((m.start(), m.end()))
    for m in _WORDS_FIRST.finditer(text):
        if any(a < m.end() and m.start() < b for a, b in taken):
            continue
        value = words_to_number(m.group(1))
        if value is None:
            continue
        fig = m.group(3)
        out.append(
            Signal(
                kind="words_figures",
                span=[m.start(), m.end()],
                text=m.group(0),
                detail={
                    "order": "words_first",
                    "figures": fig,
                    "words": m.group(1),
                    "value": value,
                    "currency": (m.group(2) or "").strip() or None,
                    "words_currency": None,
                    "consistent": _fig_value(fig) == value,
                },
            )
        )
    out.sort(key=lambda s: s.span[0])
    return out


# --- execution blocks --------------------------------------------------------

_ANCHORS = (
    ("in_witness", re.compile(r"\bIN\s+WITNESS\s+(?:WHEREOF|WHERE\s+OF)\b", re.I)),
    (
        "deed",
        re.compile(
            r"\b(?:EXECUTED|SIGNED)\s+(?:and\s+delivered\s+)?as\s+a\s+deed\b", re.I
        ),
    ),
    (
        "signed_by",
        re.compile(
            r"^\s*SIGNED\b(?:\s+(?:by|for\s+and\s+on\s+behalf\s+of|on\s+behalf\s+of))?",
            re.I,
        ),
    ),
    ("common_seal", re.compile(r"\bcommon\s+seal\b", re.I)),
    ("in_presence", re.compile(r"\bin\s+the\s+presence\s+of\b", re.I)),
    (
        "label",
        re.compile(
            r"^\s*(?:By|(?:Party\s+|Print(?:ed)?\s+|Full\s+)?Name(?:\s*(?:and|&)\s*"
            r"(?:Title|Designation))?|Title|Designation|Position|Date|Signature|Signed|Witness|"
            r"Witness(?:'s|’s)?\s+(?:signature|name|address|occupation)|"
            r"Authori[sz]ed\s+signatory|Director|Secretary)\s*:",
            re.I,
        ),
    ),
    ("signature_line", re.compile(r"^\s*(?:[_.…]{5,}|-{5,})\s*$")),
)


def _anchor(text: str) -> str | None:
    for name, rx in _ANCHORS:
        if rx.search(text):
            return name
    return None


def execution_blocks(paragraphs: list) -> list:
    """Anchors: IN WITNESS WHEREOF, executed as a deed, SIGNED by, By:/Name:/Title:."""
    texts = [
        p if isinstance(p, str) else getattr(p, "text", "") or "" for p in paragraphs
    ]
    anchors = [_anchor(t) for t in texts]
    strong = {"in_witness", "deed", "signed_by", "common_seal", "in_presence"}
    out: list[Signal] = []
    block = 0
    i = 0
    n = len(texts)
    while i < n:
        a = anchors[i]
        # a block starts at a strong anchor, or at two labels close together
        starts = a in strong
        if a == "label":
            near = [anchors[k] for k in range(i + 1, min(n, i + 5))]
            starts = any(x in ("label", "signature_line") for x in near)
        if not starts:
            i += 1
            continue
        block += 1
        j = i
        gap = 0
        members = []
        while j < n and gap <= 2:
            if anchors[j] is not None:
                members.append(j)
                gap = 0
            elif texts[j].strip():
                gap += 1
                if gap > 1:
                    break
            else:
                gap += 1
            j += 1
        for k in members:
            t = texts[k]
            lead = len(t) - len(t.lstrip())
            out.append(
                Signal(
                    kind="execution_block",
                    span=[lead, len(t.rstrip())],
                    text=t[lead : len(t.rstrip())],
                    detail={"index": k, "block": block, "anchor": anchors[k]},
                )
            )
        i = max(j, i + 1)
    return out


__all__ = ["classify", "words_figures", "execution_blocks", "words_to_number"]
