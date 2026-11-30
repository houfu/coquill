"""Multi-source alignment (AUT-11). Owner: WP-H.

Paragraph alignment (difflib on texts; best-ratio pairing inside replace
blocks, as spike 2 ``compare.py``), word-level diffs -> varying spans,
present-or-absent blocks, repeated groups. A source sharing under 50% of
paragraphs with the base is SRC009.

What comes out (``CandidateSet``):

* ``basis: diff`` -- a varying span inside a paragraph pair. Word operations
  separated by at most one equal word are merged into one span
  (``14 April`` rather than ``14`` and ``April``); the raw operations are kept
  in the alignment record. An insertion with nothing in the base gives a
  zero-width span at the insertion point.
* ``basis: presence`` -- a run of non-blank paragraphs present in one source
  and absent from the other. When the block is in the base, ``paragraph_id``
  is its first paragraph and every paragraph is an evidence item; when it is
  only in the other source, the candidate is anchored at the base paragraph
  before which it would sit (zero-width span) and the evidence quotes the
  other source.
* ``basis: repeat`` -- a repeated group (a unit of one to six paragraphs
  whose skeleton -- numbering and ``Label:`` prefixes -- repeats) whose count
  differs between sources: spike 1's milestones. Its paragraphs are not also
  reported as presence blocks.

``CandidateSet.alignment`` holds one record per other source: ``source``,
``base``, ``share`` (non-blank base paragraphs paired with a paragraph of
similar text (ratio >= 0.4) or the same ``Label:``/numbering skeleton,
divided by the non-blank base paragraphs; spike 1 0.67, spike 2 0.93, NDA
against consulting agreement 0.05),
``pairs`` (paragraph-id pairs, ``None`` on one side for unpaired), ``diffs``
(raw word operations per pair) and ``groups``. :func:`share_findings` turns a
share under :data:`MIN_SHARE` into SRC009 findings; the caller stops on them.

Standard library only (difflib, re).
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

MIN_SHARE = 0.5
#: best-ratio threshold for pairing paragraphs inside a replace block (spike 2)
PAIR_RATIO = 0.4
MAX_UNIT = 6

_TOKEN = re.compile(r"\S+|\s+")
_NUMBERING = re.compile(r"^\s*(?:\d+(?:\.\d+)*\.?|\(?[a-z]\)|\(?[ivx]+\))\s+")
_LABEL = re.compile(r"^(\s*[^:\s][^:]{0,39}):")


# --- helpers ------------------------------------------------------------------


def part_of(paragraph_id: str) -> str:
    """``src1/body/0042`` -> ``body``; ``src1/header1/0003`` -> ``header1``."""
    parts = paragraph_id.split("/")
    return parts[1] if len(parts) >= 3 else "body"


def _part_rank(part: str) -> tuple[int, str]:
    order = {"body": 0, "footnotes": 3, "endnotes": 4}
    if part.startswith("header"):
        return (1, part)
    if part.startswith("footer"):
        return (2, part)
    return (order.get(part, 5), part)


def _by_part(model) -> dict[str, list]:
    out: dict[str, list] = {}
    for p in model.paragraphs:
        out.setdefault(part_of(p.id), []).append(p)
    return out


def _ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def align_paragraphs(ta: list[str], tb: list[str]) -> list[tuple]:
    """Order-preserving pairs ``(i, j)``; ``None`` on the side that lacks it."""
    sm = SequenceMatcher(None, ta, tb, autojunk=False)
    pairs: list[tuple] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            pairs += [(i1 + k, j1 + k) for k in range(i2 - i1)]
        elif tag == "replace":
            if i2 - i1 == j2 - j1:
                pairs += [(i1 + k, j1 + k) for k in range(i2 - i1)]
                continue
            j = j1
            for i in range(i1, i2):
                best, bj = 0.0, None
                for jj in range(j, j2):
                    r = 1.0 if ta[i] == tb[jj] else _ratio(ta[i], tb[jj])
                    if r > best:
                        best, bj = r, jj
                    if best == 1.0:
                        break
                if bj is not None and best >= PAIR_RATIO:
                    pairs += [(None, jj) for jj in range(j, bj)]
                    pairs.append((i, bj))
                    j = bj + 1
                else:
                    pairs.append((i, None))
            pairs += [(None, jj) for jj in range(j, j2)]
        elif tag == "delete":
            pairs += [(i, None) for i in range(i1, i2)]
        else:
            pairs += [(None, j) for j in range(j1, j2)]
    return _pair_lone_replacements(pairs, ta, tb)


def _pair_lone_replacements(pairs: list[tuple], ta: list[str], tb: list[str]):
    """In a stretch of unpaired paragraphs between two pairs, when both sides
    start with a non-blank paragraph, those two are one paragraph rewritten in
    place (spike 1's payment terms), not a block removed and another added."""
    out: list[tuple] = []
    k, n = 0, len(pairs)
    while k < n:
        if pairs[k][0] is not None and pairs[k][1] is not None:
            out.append(pairs[k])
            k += 1
            continue
        m = k
        while m < n and (pairs[m][0] is None or pairs[m][1] is None):
            m += 1
        seg = pairs[k:m]
        a_side = [i for i, j in seg if i is not None]
        b_side = [j for i, j in seg if j is not None]
        if a_side and b_side and ta[a_side[0]].strip() and tb[b_side[0]].strip():
            first = (a_side[0], b_side[0])
            rest = [p for p in seg if p[0] != a_side[0] and p[1] != b_side[0]]
            out.append(first)
            out.extend(rest)
        else:
            out.extend(seg)
        k = m
    return out


def word_ops(a: str, b: str) -> list[dict]:
    """Raw word-level operations (spike 2 ``word_diff``)."""
    ta, tb = _TOKEN.findall(a), _TOKEN.findall(b)
    pa, pb = [0], [0]
    for t in ta:
        pa.append(pa[-1] + len(t))
    for t in tb:
        pb.append(pb[-1] + len(t))
    ops = []
    sm = SequenceMatcher(None, ta, tb, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "equal":
            ops.append(
                {
                    "op": tag,
                    "a": "".join(ta[i1:i2]),
                    "b": "".join(tb[j1:j2]),
                    "a_span": [pa[i1], pa[i2]],
                    "b_span": [pb[j1], pb[j2]],
                }
            )
    return ops


#: when less than this share of the base paragraph's characters is unchanged,
#: the whole paragraph is one varying span (spike 1's services description)
WHOLE_PARAGRAPH = 0.35


def merge_ops(a: str, b: str, ops: list[dict]) -> list[dict]:
    """Merge operations whose base gap is whitespace or one word, trim edge
    whitespace and shared edge punctuation; a mostly rewritten paragraph
    becomes one span."""
    changed = sum(op["a_span"][1] - op["a_span"][0] for op in ops)
    if ops and a.strip() and (len(a) - changed) < WHOLE_PARAGRAPH * len(a):
        ops = [
            {
                "a_span": [ops[0]["a_span"][0], ops[-1]["a_span"][1]],
                "b_span": [ops[0]["b_span"][0], ops[-1]["b_span"][1]],
            }
        ]
    merged: list[dict] = []
    for op in ops:
        if merged:
            last = merged[-1]
            gap_a = a[last["a_span"][1] : op["a_span"][0]]
            gap_b = b[last["b_span"][1] : op["b_span"][0]]
            words = gap_a.split()
            if gap_a == gap_b and len(words) <= 1:
                last["a_span"][1] = op["a_span"][1]
                last["b_span"][1] = op["b_span"][1]
                continue
        merged.append({"a_span": list(op["a_span"]), "b_span": list(op["b_span"])})
    out = []
    for m in merged:
        s, e = _trim(a, *m["a_span"])
        bs, be = _trim(b, *m["b_span"])
        while (
            e > s
            and be > bs
            and a[e - 1] == b[be - 1]
            and not a[e - 1].isalnum()
            and (a[e - 1] != "." or len(a[:s].split()) > 8)
        ):
            e, be = _trim(a, s, e - 1)[1], _trim(b, bs, be - 1)[1]
        while e > s and be > bs and a[s] == b[bs] and not a[s].isalnum():
            s, bs = _trim(a, s + 1, e)[0], _trim(b, bs + 1, be)[0]
        out.append({"a_span": [s, e], "b_span": [bs, be], "a": a[s:e], "b": b[bs:be]})
    return out


def _trim(text: str, s: int, e: int) -> tuple[int, int]:
    while s < e and text[s].isspace():
        s += 1
    while e > s and text[e - 1].isspace():
        e -= 1
    return s, e


def skeleton(text: str) -> str:
    """Numbering and ``Label:`` prefix with digits masked; ``~`` for plain text;
    ``""`` for a blank paragraph."""
    if not text.strip():
        return ""
    m = _NUMBERING.match(text)
    if m:
        return re.sub(r"\d+", "#", m.group(0).strip()) + " ~"
    m = _LABEL.match(text)
    if m:
        return re.sub(r"\d+", "#", m.group(1)) + ":"
    return "~"


def _labelled(unit: tuple) -> bool:
    """A repeatable unit has at least two lines and one ``Label:`` line."""
    return len(unit) >= 2 and any(s.endswith(":") for s in unit)


def repeat_runs(texts: list[str]) -> list[tuple[int, int, int]]:
    """Maximal non-overlapping runs ``(start, unit_len, count)`` with
    count >= 2 and a labelled unit, largest coverage first."""
    sk = [skeleton(t) for t in texts]
    found = []
    n = len(sk)
    for i in range(n):
        for size in range(1, MAX_UNIT + 1):
            unit = tuple(sk[i : i + size])
            if len(unit) < size or not _labelled(unit):
                continue
            count = 1
            while tuple(sk[i + count * size : i + (count + 1) * size]) == unit:
                count += 1
            if count >= 2:
                first_blank = 1 if sk[i] == "" else 0
                found.append((-(size * count), first_blank, size, i, count))
    found.sort()
    taken: set[int] = set()
    runs = []
    for _, _, size, i, count in found:
        cover = set(range(i, i + size * count))
        if cover & taken:
            continue
        taken |= cover
        runs.append((i, size, count))
    return sorted(runs)


def _unit_numbers(base, paras: list, size: int) -> list[dict]:
    """A typed number or letter leading a unit's paragraph that differs
    between the base's units ("3.1", "3.2", "3.3") is a varying span of its
    own, not fixed text of the loop body: one candidate on the first unit,
    with every unit's value as evidence."""
    from coquill_engine.schema.authoring import Evidence

    out = []
    units = [paras[k : k + size] for k in range(0, len(paras), size)]
    for pos in range(size):
        found = []
        for unit in units:
            m = _NUMBERING.match(unit[pos].text)
            found.append((unit[pos], m))
        if any(m is None for _, m in found):
            continue
        values = [m.group(0).strip() for _, m in found]
        if len(set(values)) < 2:
            continue
        first, m = found[0]
        start = len(m.group(0)) - len(m.group(0).lstrip())
        span = [start, start + len(values[0])]
        out.append(
            {
                "paragraph_id": first.id,
                "span": span,
                "text": values[0],
                "basis": "diff",
                "evidence": [
                    Evidence(base.source_id, q.id, v, "numbering")
                    for (q, _), v in zip(found, values)
                ],
            }
        )
    return out


def _count_unit(sk: list[str], unit: tuple) -> tuple[int, int] | None:
    """First occurrence of ``unit`` in ``sk`` and how often it repeats there."""
    size = len(unit)
    for i in range(len(sk) - size + 1):
        if tuple(sk[i : i + size]) == unit:
            count = 1
            while tuple(sk[i + count * size : i + (count + 1) * size]) == unit:
                count += 1
            return i, count
    return None


# --- main ---------------------------------------------------------------------


def align(models: list):
    """-> schema.authoring.CandidateSet. ``models[0]`` is the base."""
    from coquill_engine.schema.authoring import Candidate, CandidateSet, Evidence

    if not models:
        return CandidateSet(sources=[])
    base = models[0]
    raw: list[dict] = []  # candidates before numbering
    alignment: list[dict] = []
    base_parts = _by_part(base)
    base_index = {p.id: k for k, p in enumerate(base.paragraphs)}

    for other in models[1:]:
        other_parts = _by_part(other)
        record = {
            "source": other.source_id,
            "base": base.source_id,
            "pairs": [],
            "diffs": [],
            "groups": [],
        }
        paired_shared = 0
        base_nonblank = sum(1 for p in base.paragraphs if p.text.strip())
        for part in sorted(set(base_parts) | set(other_parts), key=_part_rank):
            pa = base_parts.get(part, [])
            pb = other_parts.get(part, [])
            ta = [p.text for p in pa]
            tb = [p.text for p in pb]
            pairs = align_paragraphs(ta, tb)
            for i, j in pairs:
                record["pairs"].append(
                    [
                        pa[i].id if i is not None else None,
                        pb[j].id if j is not None else None,
                    ]
                )
                if i is not None and j is not None and ta[i].strip():
                    if (
                        ta[i] == tb[j]
                        or skeleton(ta[i]) not in ("", "~")
                        and skeleton(ta[i]) == skeleton(tb[j])
                        or _ratio(ta[i], tb[j]) >= PAIR_RATIO
                    ):
                        paired_shared += 1

            # repeated groups (count differs between the two sources)
            in_group: set[tuple[str, int]] = set()
            ska = [skeleton(t) for t in ta]
            skb = [skeleton(t) for t in tb]
            units = {}
            for side, texts in (("a", ta), ("b", tb)):
                for start, size, count in repeat_runs(texts):
                    sk = ska if side == "a" else skb
                    units.setdefault(tuple(sk[start : start + size]), None)
            for unit in units:
                ha = _count_unit(ska, unit)
                hb = _count_unit(skb, unit)
                if ha is None or hb is None or ha[1] == hb[1]:
                    continue
                size = len(unit)
                a_ids = [p.id for p in pa[ha[0] : ha[0] + size * ha[1]]]
                b_ids = [p.id for p in pb[hb[0] : hb[0] + size * hb[1]]]
                for k in range(ha[0], ha[0] + size * ha[1]):
                    in_group.add(("a", k))
                for k in range(hb[0], hb[0] + size * hb[1]):
                    in_group.add(("b", k))
                first = pa[ha[0]]
                ev = [
                    Evidence(
                        base.source_id,
                        pid,
                        base.paragraphs[base_index[pid]].text,
                        "repeat",
                    )
                    for pid in a_ids
                ] + [
                    Evidence(other.source_id, pid, t.text, "repeat")
                    for pid, t in zip(b_ids, pb[hb[0] : hb[0] + size * hb[1]])
                ]
                record["groups"].append(
                    {
                        "unit": list(unit),
                        "counts": {base.source_id: ha[1], other.source_id: hb[1]},
                        "base_paragraphs": a_ids,
                        "other_paragraphs": b_ids,
                    }
                )
                raw.append(
                    {
                        "paragraph_id": first.id,
                        "span": [0, len(first.text)],
                        "text": first.text,
                        "basis": "repeat",
                        "evidence": ev,
                        "unit_size": size,
                    }
                )
                raw.extend(_unit_numbers(base, pa[ha[0] : ha[0] + size * ha[1]], size))

            # varying spans inside paired paragraphs
            for i, j in pairs:
                if i is None or j is None or ta[i] == tb[j]:
                    continue
                ops = word_ops(ta[i], tb[j])
                record["diffs"].append({"a": pa[i].id, "b": pb[j].id, "ops": ops})
                for m in merge_ops(ta[i], tb[j], ops):
                    if not m["a"] and not m["b"]:
                        continue  # whitespace-only difference
                    raw.append(
                        {
                            "paragraph_id": pa[i].id,
                            "span": m["a_span"],
                            "text": m["a"],
                            "basis": "diff",
                            "evidence": [
                                Evidence(base.source_id, pa[i].id, m["a"]),
                                Evidence(other.source_id, pb[j].id, m["b"]),
                            ],
                        }
                    )

            # present-or-absent blocks (blank-only runs are residue, not blocks)
            run: list[tuple] = []

            def flush(run=run):
                if not run:
                    return
                side = run[0][0]
                idxs = [k for _, k, _ in run]
                texts = ta if side == "a" else tb
                if all(not texts[k].strip() for k in idxs):
                    run.clear()
                    return
                # trim blank edges
                while idxs and not texts[idxs[0]].strip():
                    idxs.pop(0)
                while idxs and not texts[idxs[-1]].strip():
                    idxs.pop()
                if side == "a":
                    first = pa[idxs[0]]
                    raw.append(
                        {
                            "paragraph_id": first.id,
                            "span": [0, len(first.text)],
                            "text": first.text,
                            "basis": "presence",
                            "evidence": [
                                Evidence(
                                    base.source_id, pa[k].id, pa[k].text, "present"
                                )
                                for k in idxs
                            ]
                            + [Evidence(other.source_id, "", "(absent)", "absent")],
                            "block": [pa[k].id for k in idxs],
                        }
                    )
                else:
                    anchor = run[0][2]
                    raw.append(
                        {
                            "paragraph_id": anchor.id if anchor is not None else "",
                            "span": [0, 0],
                            "text": "",
                            "basis": "presence",
                            "evidence": [
                                Evidence(
                                    base.source_id,
                                    anchor.id if anchor else "",
                                    "(absent)",
                                    "absent",
                                )
                            ]
                            + [
                                Evidence(
                                    other.source_id, pb[k].id, pb[k].text, "present"
                                )
                                for k in idxs
                            ],
                            "block": [],
                        }
                    )
                run.clear()

            next_base: list = [None] * (len(pairs) + 1)
            nb = None
            for n in range(len(pairs) - 1, -1, -1):
                if pairs[n][0] is not None:
                    nb = pa[pairs[n][0]]
                next_base[n] = nb
            for n, (i, j) in enumerate(pairs):
                if i is not None and j is None and ("a", i) not in in_group:
                    if run and run[0][0] != "a":
                        flush()
                    run.append(("a", i, None))
                elif i is None and j is not None and ("b", j) not in in_group:
                    if run and run[0][0] != "b":
                        flush()
                    run.append(("b", j, next_base[n]))
                else:
                    flush()
            flush()

        record["share"] = (
            round(paired_shared / base_nonblank, 4) if base_nonblank else 0.0
        )
        alignment.append(record)

    # signals of the base (several sources: they still count as evidence)
    cands = _merge(raw, base_index)
    out = []
    for n, c in enumerate(cands, 1):
        out.append(
            Candidate(
                id=f"C{n:03d}",
                paragraph_id=c["paragraph_id"],
                span=c["span"],
                text=c["text"],
                basis=c["basis"],
                evidence=c["evidence"],
                single_source=False,
            )
        )
    return CandidateSet(
        sources=[m.source_id for m in models], candidates=out, alignment=alignment
    )


def _merge(raw: list[dict], base_index: dict[str, int]) -> list[dict]:
    """Merge candidates from several other sources that cover the same base
    span with the same basis; sort in document order."""
    merged: dict[tuple, dict] = {}
    for c in raw:
        key = (c["paragraph_id"], tuple(c["span"]), c["basis"], c["text"])
        if c["basis"] == "presence" and not c.get("block"):
            key = key + (tuple(e.text for e in c["evidence"]),)
        if key in merged:
            seen = {
                (e.source_id, e.paragraph_id, e.text) for e in merged[key]["evidence"]
            }
            for e in c["evidence"]:
                if (e.source_id, e.paragraph_id, e.text) not in seen:
                    merged[key]["evidence"].append(e)
        else:
            merged[key] = dict(c, evidence=list(c["evidence"]))
    rank = {"repeat": 0, "presence": 1, "diff": 2}
    return sorted(
        merged.values(),
        key=lambda c: (
            base_index.get(c["paragraph_id"], 10**9),
            c["span"][0],
            rank.get(c["basis"], 3),
        ),
    )


def share_findings(cs, names: dict[str, str] | None = None) -> list:
    """SRC009 for each other source whose share of base paragraphs is under
    :data:`MIN_SHARE` (hard rule 6: probably a different form)."""
    from coquill_engine.lint.registry import make

    out = []
    for rec in cs.alignment:
        if rec.get("share", 1.0) < MIN_SHARE:
            name = (names or {}).get(rec["source"], rec["source"])
            out.append(
                make("SRC009", subject=rec["source"], file=name, ratio=rec["share"])
            )
    return out
