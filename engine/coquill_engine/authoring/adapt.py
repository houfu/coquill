"""A draft from an earlier document, without the authoring gates (DESIGN.md §27).

``adapt`` is for the user who hands over one earlier document and wants the
next one like it, now. It is not authoring: nobody approves anything, nothing
is written to ``templates/``, and the result is never ``ready``. What it
keeps from authoring is the part that code can prove:

* the model names exact text of the document and what becomes of it (a
  field, a removal, an optional passage, a place for added text); it never
  hands the engine a rewritten document;
* ``authoring.tagger`` applies those edits to a copy, the same engine that
  tags a template at S4, with the same refusals;
* ``authoring.invariant`` proves that the copy minus its tags is the
  document, so every word of the output that is not a recorded answer is a
  word of the earlier document.

The pack is written to ``<root>/.coquill/packs/<key>/<name>/`` with an
overlay that sets ``review: required``: every output is a ``_DRAFT`` until a
person signs it off. ``origin.json`` and the response list every change.

Body (YAML, then ``!end``)::

    name: demand_letter              # optional: the pack's name
    replace:
      - {find: "Flax Cove Instruments Pte. Ltd.", field: creditor_name}
      - {find: "14 calendar days", field: payment_period, occurrence: 1}
    remove:
      - "Our client will seek interest and costs."
    optional:
      - {find: "Please quote the invoice number.", field: include_quote_line}
      - {find: "Less credit note", field: include_credit_row, row: true}
    insert:
      - {after: "placed by Birch Co.", field: extra_sentence}

``find`` is exact text inside one paragraph (a line break inside a paragraph
is ``\\n``). Every occurrence is taken unless ``occurrence: n`` picks one
(1-based, in document order). A ``find`` that starts or ends on a letter or
digit must start or end a word: ``A-1`` does not match inside ``A-10``.
A match that lies inside a longer text which another entry replaces or
removes goes with the longer one (a name inside a sentence replaced whole);
any other overlap is refused.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
RESERVED = frozenset({"loop", "true", "false", "none", "and", "or", "not", "in", "if"})
OPS = ("replace", "remove", "optional", "insert")
BLOCK_TYPES = ("text", "text_block", "date", "money", "number")
SOURCE_ID = "src1"
MAX_SHOWN = 60


@dataclass
class Problem:
    """One body entry that could not be placed. ``where``: ``replace[2]``."""

    lineno: int
    where: str
    reason: str
    suggestions: list[str] = field(default_factory=list)


@dataclass
class Span:
    """A resolved edit: ``[start, end)`` of paragraph ``pid``."""

    op: str
    where: str
    pid: str
    start: int
    end: int
    literal: str
    field: str | None = None
    block: str = "inline"  # inline | p | tr
    lineno: int = 0


@dataclass
class Adapted:
    """What :func:`build` made. ``changes`` are the lines the user reads."""

    name: str
    pack_dir: Path
    template: Path
    fields: list[str]
    changes: list[str]
    change_records: list[dict[str, Any]]
    invariant: str


class Refused(Exception):
    """The body cannot be applied as written; nothing was written."""

    def __init__(self, problems: list[Problem]):
        super().__init__(f"{len(problems)} entries could not be placed")
        self.problems = problems


def shown(text: str, limit: int = MAX_SHOWN) -> str:
    text = text.replace("\n", "\\n")
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return '"%s"' % text


# --- reading the body ---------------------------------------------------------


def _entries(data: dict, op: str, problems: list[Problem], counter: list[int]):
    raw = data.get(op)
    if raw is None:
        return []
    if not isinstance(raw, list):
        counter[0] += 1
        problems.append(Problem(counter[0], op, "must be a list of entries"))
        return []
    out = []
    key = "after" if op == "insert" else "find"
    for n, item in enumerate(raw, start=1):
        counter[0] += 1
        where = f"{op}[{n}]"
        if isinstance(item, str) and op == "remove":
            item = {"find": item}
        if not isinstance(item, dict):
            problems.append(Problem(counter[0], where, "must be a mapping"))
            continue
        extra = sorted(set(item) - {key, "field", "occurrence", "row", "type"})
        if extra:
            problems.append(
                Problem(counter[0], where, "unknown key: " + ", ".join(extra))
            )
            continue
        text = item.get(key)
        if not isinstance(text, str) or not text.strip():
            problems.append(
                Problem(counter[0], where, f"needs `{key}`: exact text of the document")
            )
            continue
        name = item.get("field")
        if op == "remove":
            if name is not None:
                problems.append(
                    Problem(counter[0], where, "a removal has no field (use optional)")
                )
                continue
        elif not isinstance(name, str) or not NAME_RE.match(name) or name in RESERVED:
            problems.append(
                Problem(
                    counter[0],
                    where,
                    "needs `field`: a name in lower case with underscores "
                    "(e.g. creditor_name)",
                )
            )
            continue
        occurrence = None
        if item.get("occurrence") not in (None, "", "all", "every"):
            try:
                occurrence = int(item["occurrence"])
            except (TypeError, ValueError):
                occurrence = 0
            if occurrence < 1:
                problems.append(
                    Problem(
                        counter[0], where, "`occurrence` is a number from 1, or all"
                    )
                )
                continue
        ftype = item.get("type")
        if ftype is not None and (op != "replace" and op != "insert"):
            problems.append(Problem(counter[0], where, "`type` goes with a field"))
            continue
        if ftype is not None and ftype not in BLOCK_TYPES:
            problems.append(
                Problem(counter[0], where, "`type` is one of " + ", ".join(BLOCK_TYPES))
            )
            continue
        row = str(item.get("row", "")).strip().lower() in ("true", "yes", "1")
        if row and op != "optional":
            problems.append(Problem(counter[0], where, "`row` goes with optional"))
            continue
        out.append(
            {
                "lineno": counter[0],
                "where": where,
                "text": text,
                "field": name,
                "occurrence": occurrence,
                "row": row,
                "type": ftype,
            }
        )
    return out


# --- placing the entries ------------------------------------------------------


def _bounded(text: str, start: int, end: int) -> bool:
    """The match is not a piece of a longer word or number."""
    if text[start].isalnum() and start > 0 and text[start - 1].isalnum():
        return False
    if text[end - 1].isalnum() and end < len(text) and text[end].isalnum():
        return False
    return True


def _occurrences(paragraphs, needle: str) -> tuple[list[tuple[str, int, int]], int]:
    """Matches of ``needle`` in document order, and how many more were pieces
    of a longer word."""
    hits: list[tuple[str, int, int]] = []
    partial = 0
    for para in paragraphs:
        at = para.text.find(needle)
        while at >= 0:
            if _bounded(para.text, at, at + len(needle)):
                hits.append((para.id, at, at + len(needle)))
                at = para.text.find(needle, at + len(needle))
            else:
                partial += 1
                at = para.text.find(needle, at + 1)
    return hits, partial


def _near(paragraphs, needle: str) -> list[str]:
    """The paragraph that most resembles a ``find`` that matched nothing."""
    import difflib

    words = [w for w in re.findall(r"\w+", needle.lower()) if len(w) > 2]
    if not words:
        return []
    best, score = None, 0.0
    for para in paragraphs:
        low = para.text.lower()
        got = sum(1 for w in words if w in low) / len(words)
        got += difflib.SequenceMatcher(None, needle.lower(), low).ratio() / 2
        if got > score:
            best, score = para, got
    if best is None or score < 0.6:
        return []
    return [shown(best.text, 160)]


def _tidy(text: str, start: int, end: int) -> tuple[int, int]:
    """Widen a removal over one neighbouring space, so that taking a sentence
    out leaves neither two spaces nor a space at an edge."""
    before = text[start - 1] if start > 0 else ""
    after = text[end] if end < len(text) else ""
    if start == 0 and end == len(text):
        return start, end
    if before == " " and after in (" ", "", "\n"):
        return start - 1, end
    if after == " " and before in ("", "\n"):
        return start, end + 1
    return start, end


def place(paragraphs, data: dict) -> tuple[list[Span], dict[str, str]]:
    """Resolve the body against the paragraph model. Raises :class:`Refused`
    with every entry that cannot be placed (nothing is partly applied)."""
    problems: list[Problem] = []
    counter = [0]
    unknown = sorted(set(data) - set(OPS) - {"name"})
    if unknown:
        problems.append(
            Problem(
                0,
                "body",
                "unknown key: "
                + ", ".join(unknown)
                + "; keys: name, "
                + ", ".join(OPS),
            )
        )
    by_id = {p.id: p for p in paragraphs}
    spans: list[Span] = []
    types: dict[str, str] = {}
    for op in OPS:
        for e in _entries(data, op, problems, counter):
            hits, partial = _occurrences(paragraphs, e["text"])
            if not hits:
                why = "this text is not in the document"
                if partial:
                    why += " as a whole word (it is inside a longer one)"
                elif "\n" not in e["text"] and any(
                    e["text"].split()[0] in p.text for p in paragraphs
                ):
                    why += " within one paragraph, exactly as written"
                problems.append(
                    Problem(e["lineno"], e["where"], why, _near(paragraphs, e["text"]))
                )
                continue
            if e["occurrence"] is not None:
                if e["occurrence"] > len(hits):
                    problems.append(
                        Problem(
                            e["lineno"],
                            e["where"],
                            f"occurrence {e['occurrence']} asked, but the text is "
                            f"there {len(hits)} time(s)",
                        )
                    )
                    continue
                hits = [hits[e["occurrence"] - 1]]
            elif op == "insert" and len(hits) > 1:
                problems.append(
                    Problem(
                        e["lineno"],
                        e["where"],
                        f"the text is there {len(hits)} times: say which with "
                        "`occurrence: n`",
                    )
                )
                continue
            for pid, start, end in hits:
                text = by_id[pid].text
                block = "inline"
                if op == "insert":
                    start = end
                elif op == "remove":
                    if start == 0 and end == len(text):
                        block = "p"
                    else:
                        start, end = _tidy(text, start, end)
                elif op == "optional":
                    if e["row"]:
                        block = "tr"
                    elif start == 0 and end == len(text):
                        block = "p"
                    else:
                        start, end = _tidy(text, start, end)
                spans.append(
                    Span(
                        op=op,
                        where=e["where"],
                        pid=pid,
                        start=start,
                        end=end,
                        literal=text[start:end],
                        field=e["field"],
                        block=block,
                        lineno=e["lineno"],
                    )
                )
            if e["field"] and op in ("replace", "insert"):
                ftype = e["type"] or ("text_block" if "\n" in e["text"] else None)
                if ftype and types.setdefault(e["field"], ftype) != ftype:
                    problems.append(
                        Problem(
                            e["lineno"],
                            e["where"],
                            f"field {e['field']} is given two types",
                        )
                    )
    if counter[0] == 0 and not problems:
        problems.append(
            Problem(
                0, "body", "nothing to do: give replace, remove, optional or insert"
            )
        )
    spans = _subsume(spans, problems)
    problems.extend(_conflicts(spans))
    names: dict[str, str] = {}
    for s in spans:
        if not s.field:
            continue
        kind = "yes/no" if s.op == "optional" else "text"
        if names.setdefault(s.field, kind) != kind:
            problems.append(
                Problem(
                    s.lineno,
                    s.where,
                    f"field {s.field} is both a yes/no (optional) and a text field",
                )
            )
    if problems:
        raise Refused(sorted(problems, key=lambda p: p.lineno))
    return spans, types


def _subsume(spans: list[Span], problems: list[Problem]) -> list[Span]:
    """Drop a ``replace`` or ``remove`` match that lies inside a longer text
    which is itself replaced or removed: the longer one decides what stands
    there (a party's name inside a sentence that is replaced whole). An entry
    left with no match at all is a problem, not a silent no-op."""
    kept: list[Span] = []
    for s in spans:
        inside = None
        if s.op in ("replace", "remove") and s.block == "inline":
            for o in spans:
                if o is s or o.pid != s.pid or o.op not in ("replace", "remove"):
                    continue
                whole = o.block == "p"
                longer = (o.end - o.start) > (s.end - s.start)
                if whole or (longer and o.start <= s.start and s.end <= o.end):
                    inside = o
                    break
        if inside is None:
            kept.append(s)
    alive = {s.where for s in kept}
    seen: set[str] = set()
    for s in spans:
        if s.where not in alive and s.where not in seen:
            seen.add(s.where)
            problems.append(
                Problem(
                    s.lineno,
                    s.where,
                    f"every place this text stands ({shown(s.literal)}) is inside "
                    "a longer text that another entry replaces or removes: leave "
                    "this entry out",
                )
            )
    return kept


def _conflicts(spans: list[Span]) -> list[Problem]:
    out: list[Problem] = []
    by_para: dict[str, list[Span]] = {}
    for s in spans:
        by_para.setdefault(s.pid, []).append(s)
    for items in by_para.values():
        items = sorted(items, key=lambda s: (s.start, s.end))
        whole = [s for s in items if s.block in ("p", "tr")]
        for w in whole:
            for s in items:
                if s is not w and (w.op == "remove" or s.block in ("p", "tr")):
                    out.append(
                        Problem(
                            s.lineno,
                            s.where,
                            f"overlaps {w.where}, which takes the whole paragraph "
                            f"or row ({shown(w.literal)})",
                        )
                    )
        inline = [s for s in items if s.block == "inline"]
        for a, b in zip(inline, inline[1:]):
            if b.start < a.end or (a.start == a.end == b.start == b.end):
                out.append(
                    Problem(
                        b.lineno,
                        b.where,
                        f"overlaps {a.where} ({shown(a.literal or b.literal)}); "
                        "make the two texts separate",
                    )
                )
    seen: set[tuple[str, str]] = set()
    unique = []
    for p in out:
        if (p.where, p.reason) not in seen:
            seen.add((p.where, p.reason))
            unique.append(p)
    return unique


# --- the plan -----------------------------------------------------------------


def plan_for(spans: list[Span], paragraphs, base_sha256: str):
    from coquill_engine.schema.authoring import PlanEntry, TagPlan

    by_id = {p.id: p for p in paragraphs}
    entries = []
    order = sorted(spans, key=lambda s: (s.pid, s.start, s.end))
    for n, s in enumerate(order, start=1):
        text = by_id[s.pid].text
        common = dict(
            row_id=f"A{n:03d}",
            paragraph_id=s.pid,
            span=[s.start, s.end],
            literal=s.literal,
            expected_paragraph_text=text,
        )
        if s.op == "replace":
            entries.append(
                PlanEntry(op="wrap_variable", tag="{{ %s }}" % s.field, **common)
            )
        elif s.op == "insert":
            # the added text brings its own leading space, and only when given
            lead = " " if s.start > 0 and not text[s.start - 1].isspace() else ""
            tag = "{%% if %s != '' %%}%s{{ %s }}{%% endif %%}" % (
                s.field,
                lead,
                s.field,
            )
            entries.append(PlanEntry(op="insert_control", tag=tag, **common))
        elif s.op == "remove":
            entries.append(
                PlanEntry(op="remove_alternative", tag="", block=s.block, **common)
            )
        else:  # optional
            lead = {"inline": "", "p": "p", "tr": "tr"}[s.block]
            entries.append(
                PlanEntry(
                    op="wrap_condition",
                    tag="{%%%s if %s %%}" % (lead, s.field),
                    block=s.block,
                    **common,
                )
            )
    return TagPlan(base_source_id=SOURCE_ID, base_sha256=base_sha256, entries=entries)


def describe(spans: list[Span]) -> tuple[list[str], list[dict[str, Any]]]:
    """The change list: one line per distinct edit, with its count."""
    grouped: dict[tuple, list[Span]] = {}
    for s in spans:
        grouped.setdefault(
            (s.op, s.field, s.literal if s.op != "insert" else s.where), []
        ).append(s)
    lines: list[str] = []
    records: list[dict[str, Any]] = []
    for (op, name, _key), items in grouped.items():
        first = items[0]
        count = len(items)
        times = f" x{count}" if count > 1 else ""
        if op == "replace":
            lines.append(f"{name} replaces {shown(first.literal)}{times}")
        elif op == "remove":
            lines.append(f"removed {shown(first.literal)}{times}")
        elif op == "optional":
            what = {"inline": "", "p": " (paragraph)", "tr": " (table row)"}[
                first.block
            ]
            lines.append(
                f"{name} (yes/no) keeps or drops {shown(first.literal)}{what}{times}"
            )
        else:
            lines.append(f"{name} is added text at one place")
        records.append(
            {
                "op": op,
                "field": name,
                "text": first.literal,
                "count": count,
                "paragraphs": sorted({s.pid for s in items}),
            }
        )
    return lines, records


def overlay_text(name: str, source_name: str, spans: list[Span], types: dict[str, str]):
    """The overlay of an adapted pack: draft, review required, and for each
    field a help line saying what it stands in for."""
    from coquill_engine import yamlio

    fields: dict[str, dict[str, str]] = {}
    for s in spans:
        if not s.field or s.field in fields:
            continue
        if s.op == "replace":
            entry = {"help": f"Replaces {shown(s.literal, 120)} of {source_name}."}
        elif s.op == "insert":
            entry = {
                "help": f"Text added to {source_name}; leave it out to add nothing.",
                "required": "false",
            }
        else:
            entry = {"help": f"Keep {shown(s.literal, 120)} of {source_name}?"}
        if s.field in types:
            entry["type"] = types[s.field]
        fields[s.field] = entry
    data = {
        "coquill": "3",
        "meta": {
            "display_name": f"{name} (adapted from {source_name})",
            "description": f"A draft adapted from {source_name}. Nobody approved it "
            "as a template.",
            "status": "draft",
        },
        "review": "required",
        "fields": fields,
    }
    return yamlio.dump(data)


def pack_key(source_sha256: str, body_sha256: str) -> str:
    return hashlib.sha256(
        f"{source_sha256}\0{body_sha256}".encode("utf-8")
    ).hexdigest()[:12]


def build(
    source: Path,
    data: dict,
    *,
    body_sha256: str,
    packs_root: Path,
) -> Adapted:
    """Make the adapted pack for ``source`` (a ``.docx``, ``.md`` or ``.txt``).

    Raises :class:`Refused` (entries that cannot be placed), ``TagRefused``
    (the tagger would have to cross something it must not), ``InvariantFailed``
    (the proof did not hold: a bug, never written out) or the compile errors of
    the resulting template. Nothing is left behind on any of them."""
    import shutil
    import tempfile

    from coquill_engine import util
    from coquill_engine.authoring import extract, invariant, tagger
    from coquill_engine.errors import GrammarError, InvariantFailed
    from coquill_engine.template import takein
    from coquill_engine.template.compiler import compile_pack
    from coquill_engine.template.pack import _make_pack

    source = Path(source)
    takein.refuse_unreadable(source)
    source_sha = util.sha256_file(source)
    raw_name = data.get("name")
    if raw_name is not None and not isinstance(raw_name, str):
        raise GrammarError("`name` is one word for the draft, e.g. demand_letter")
    name = takein.safe_name(raw_name or source.stem)
    pack_dir = Path(packs_root) / pack_key(source_sha, body_sha256) / name
    packs_root = Path(packs_root)
    packs_root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=".adapt-", dir=packs_root))
    try:
        stage = work / name
        (stage / "source").mkdir(parents=True)
        base = stage / "source" / f"{name}.docx"
        takein.docx_for(source, base)
        base_sha = util.sha256_file(base)
        model = extract.build_model(base, SOURCE_ID, base_sha)
        if any("{{" in p.text or "{%" in p.text for p in model.paragraphs):
            raise GrammarError(
                f"{source.name} already holds template tags",
                hint=f"it is a template: start it (`start` with the path to "
                f"{source.name})",
            )
        spans, types = place(model.paragraphs, data)
        plan = plan_for(spans, model.paragraphs, base_sha)
        template = stage / f"{name}.docx"
        tagger.apply_plan(base, plan, template)
        report = invariant.check(base, template, plan)
        if report.result != "PASS":
            failed = [c for c in report.checks if c.status == "FAIL"]
            raise InvariantFailed(
                "the adapted copy is not the document plus the listed changes: "
                + "; ".join(f"{c.name} ({c.detail})" for c in failed),
                hint="nothing was written; make the texts smaller or separate",
            )
        (stage / "coquill.yaml").write_text(
            overlay_text(name, source.name, spans, types),
            encoding="utf-8",
            newline="\n",
        )
        changes, records = describe(spans)
        takein.write_origin(
            stage,
            {
                "kind": "adapted",
                "format": takein.source_format(source),
                "source_name": source.name,
                "source_sha256": source_sha,
                "base_sha256": base_sha,
                "body_sha256": body_sha256,
                "plan_sha256": report.plan_sha256,
                "changes": records,
            },
        )
        compiled = compile_pack(_make_pack(stage, template))
        fields = list(compiled.order) or sorted(compiled.fields)
        cache = stage / ".coquill"
        if cache.exists():  # compiled under the staging path: not kept
            shutil.rmtree(cache, ignore_errors=True)
        if pack_dir.exists():
            shutil.rmtree(pack_dir)
        pack_dir.parent.mkdir(parents=True, exist_ok=True)
        stage.rename(pack_dir)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return Adapted(
        name=name,
        pack_dir=pack_dir,
        template=pack_dir / f"{name}.docx",
        fields=fields,
        changes=changes,
        change_records=records,
        invariant=report.result,
    )
