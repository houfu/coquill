"""S2/S3 proposal table and Gate 1 (AUT-4, AUT-14). Owner: WP-H.

Code candidates + model proposals (YAML body) -> ProposalTable; every row
starts ``unknown``; no bulk accept: each decision line names one row.
Gate 1 passes only when no row is unknown, every row has a decision, names
are valid/unique/lint-clean (NAM errors none), every option has wording for
every branch with its origin, no row lacks evidence, and each row's
``questions`` were answered. Passing writes plan.json.

``ws`` is package G's workspace handle: ``ws.dir`` (the workspace folder) and
``ws.record`` (``schema.authoring.Workspace``). A plain ``Path`` also works
(the record is then read from ``workspace.json``).

Rules this module adds to the contract (WP-H; see the report):

* Rows. ``build_candidates`` creates one row per code candidate, class
  ``unknown``, ``proposed_by: code``, so a candidate the model leaves out is
  still a row the author must decide. Row ids are stable: a re-run matches
  rows by (paragraph id, span).
* Questions. Code sets a floor of ``questions`` per row from its basis
  (difference: Q1 Q4 Q6, plus Q5 when the literal occurs in several
  paragraphs and Q3 when another row shows the same values; presence block:
  Q1 Q2; repeated group: Q1 Q4; bracket shapes as in report 14) and, at the
  gate, from the decided class (variable: Q4 Q6, plus Q7 for a choice;
  option: Q1 Q2). The model may add codes, never remove them.
* The model's body is checked, never trusted: unknown keys (``decision``,
  ``by``, ``wording``, ...) reject the line; the model may say an option
  exists but never draft its wording (hard rule 1); a ``where:`` row needs
  evidence (a signal or a difference at that span). The body is the model's
  channel, so it cannot add a row or mark one the author's. The author adds
  rows at S3 through ``author decide``'s ``add:`` list (:func:`_author_row`),
  recorded ``proposed_by: author`` and counted by :func:`miss_rate_line`.
* Hard rule 2. A row from a difference between precedents is accepted as
  an option only when the author's own decision line says ``class: option``;
  the model's proposed class is not enough.
* Names: ``[a-z][a-z0-9]*(_[a-z0-9]+)*``, or ``<list>.<attr>`` for an item
  field of an accepted repeated group; not a keyword, ``loop`` or ``item``.
  Two accepted rows may share a name only when one lists the other in
  ``linked_to`` (one value in several places, Q3).
* Added wording (an option branch that is neither the base literal nor text
  found in any source) needs ``wording_origin`` ``author`` or
  ``model_accepted``; it is copied onto every plan entry of the row, and
  freeze shows ``model_accepted`` rows again at Gate 2. Wording may not
  contain ``{{``, ``{%`` or ``{#``.

Plan entries (``TagPlan``), in package I's conventions (``authoring/tagger``;
the spike 1 plan and the bracketed form are tagged and pass the invariant
check in the tests). The closing ``endif``/``endfor`` is never in ``tag``:
the tagger derives it.

* variable -> ``wrap_variable`` (inline), ``tag`` ``{{ name }}`` (an item
  field ``list.attr`` -> ``{{ item.attr }}``). Every occurrence when the Q5
  answer says "every"/"all" (as a word, without "only"), else only the row's
  own span.
* variable on a repeated group -> ``wrap_condition``, ``block: p``, over the
  first unit (``paragraph_id`` .. ``end_paragraph_id``) with ``tag``
  ``{%p for item in name %}`` (``loop_rows`` is table rows only); each further
  unit -> ``remove_alternative``, ``block: p``, ``literal`` the unit's texts
  joined by newlines.
* option on a paragraph block, or on a signal span that is the whole
  paragraph -> ``wrap_condition``, ``block: p``, ``tag`` ``{%p if name %}``;
  an optional clause's own ``[`` and ``]`` -> two inline ``remove_scaffolding``
  entries. Wording for the absent branch of a block is refused at Gate 1.
* option inside a paragraph with no other wording -> ``wrap_condition``
  inline, ``tag`` ``{% if name %}``. With wording for the other branch, or a
  choice -> ``wrap_variable`` whose ``tag`` is the whole replacement
  (``{% if name %}T{% else %}F{% endif %}``, ``{% if name == 'k1' %}..{% elif
  .. %}..{% endif %}``) and ``wording_origin`` (``author`` when the author
  declared none: the branch wording was the base's own).
* artefact -> ``remove_scaffolding`` (inline span; ``block: p`` for a whole
  paragraph or a paragraph block).
* one_off and rejected rows -> no entry. An accepted row that yields no entry
  fails Gate 1.
"""

from __future__ import annotations

import keyword
import re
from pathlib import Path
from typing import Any

#: rows per page of the Markdown table
PAGE_SIZE = 25
QUOTE_WORDS = 8

_NAME = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$")
_ROW_ID = re.compile(r"^R\d{3,}$")
_CAND_ID = re.compile(r"^C\d{3,}$")
_RESERVED = frozenset(
    {"loop", "item", "true", "false", "none", "endif", "endfor", "elif", "endraw"}
    | {k.lower() for k in keyword.kwlist}
)
_JINJA = ("{{", "{%", "{#", "}}", "%}", "#}")

#: keys a model proposal row may carry (DESIGN §12.4)
_ROW_KEYS = {
    "candidate",
    "where",
    "class",
    "name",
    "type",
    "format",
    "question",
    "questions",
    "linked_to",
    "when_absent",
}
_DECIDING_KEYS = {
    "decision",
    "decided",
    "action",
    "accept",
    "accepted",
    "by",
    "wording",
    "wording_origin",
    "answers",
}
_DECISION_KEYS = {
    "action",
    "name",
    "class",
    "type",
    "wording",
    "wording_origin",
    "answers",
}
_ORIGINS = ("author", "model_accepted")
_WHEN_ABSENT = ("nothing", "author_wording")
_EXCLUDED_SIGNALS = {"xref_field"}


# --- workspace access ---------------------------------------------------------


def ws_dir(ws) -> Path:
    if isinstance(ws, (str, Path)):
        return Path(ws)
    for attr in ("dir", "path", "root"):
        value = getattr(ws, attr, None)
        if value is not None:
            return Path(value)
    raise TypeError("workspace handle has no directory")


def ws_record(ws):
    from coquill_engine.schema._base import loads
    from coquill_engine.schema.authoring import Workspace

    rec = getattr(ws, "record", None)
    if rec is not None:
        return rec
    path = ws_dir(ws) / "workspace.json"
    return loads(Workspace, path.read_text(encoding="utf-8"))


def _write(path: Path, text: str) -> None:
    from coquill_engine import util

    path.parent.mkdir(parents=True, exist_ok=True)
    util.atomic_write(path, text.encode("utf-8"))


def _source_ids(ws) -> list[str]:
    """Base first, then the others in intake order; refused sources skipped."""
    rec = ws_record(ws)
    sources = [s for s in rec.sources if not s.refused]
    base = [s for s in sources if s.role == "base"]
    others = [s for s in sources if s.role != "base"]
    return [s.source_id for s in base + others]


def load_models(ws) -> list:
    from coquill_engine.errors import FileMissing
    from coquill_engine.schema._base import loads
    from coquill_engine.schema.authoring import ParagraphModel

    out = []
    for sid in _source_ids(ws):
        path = ws_dir(ws) / "extract" / f"{sid}.json"
        if not path.is_file():
            raise FileMissing(
                f"no paragraph model for {sid}",
                hint="run `author extract` first",
            )
        out.append(loads(ParagraphModel, path.read_text(encoding="utf-8")))
    return out


def load_table(ws):
    from coquill_engine.errors import FileMissing
    from coquill_engine.schema._base import loads
    from coquill_engine.schema.authoring import ProposalTable

    path = ws_dir(ws) / "proposal.json"
    if not path.is_file():
        raise FileMissing(
            "no proposal table yet", hint="run `author propose` with no body first"
        )
    return loads(ProposalTable, path.read_text(encoding="utf-8"))


def load_candidates(ws):
    from coquill_engine.schema._base import loads
    from coquill_engine.schema.authoring import CandidateSet

    path = ws_dir(ws) / "candidates.json"
    if not path.is_file():
        return None
    return loads(CandidateSet, path.read_text(encoding="utf-8"))


def save_table(ws, table, models=None) -> list[str]:
    from coquill_engine.schema._base import dumps

    _write(ws_dir(ws) / "proposal.json", dumps(table))
    clauses = clause_map(table, models) if models else None
    _write(ws_dir(ws) / "proposal.md", render_markdown(table, clauses=clauses))
    return ["proposal.json", "proposal.md"]


# --- helpers ------------------------------------------------------------------


def _para_index(models) -> dict[str, Any]:
    return {p.id: p for m in models for p in m.paragraphs}


def quote_words(text: str, n: int = QUOTE_WORDS) -> str:
    words = text.split()
    return " ".join(words) if len(words) <= n else " ".join(words[:n]) + " …"


def _context(text: str, span: list[int], label: str, n: int = 4) -> str:
    """``… before **[label]** after …`` with about ``n`` words each side."""
    before = text[: span[0]].split()
    after = text[span[1] :].split()
    left = ("… " if len(before) > n else "") + " ".join(before[-n:])
    right = " ".join(after[:n]) + (" …" if len(after) > n else "")
    return f"{left} **[{label}]** {right}".strip()


def name_problem(name: Any) -> str | None:
    """None when ``name`` is a usable field name (see module docstring)."""
    if not isinstance(name, str) or not name:
        return "a name is required"
    parts = name.split(".")
    if len(parts) > 2:
        return f"`{name}` has more than one dot"
    for part in parts:
        if not _NAME.match(part):
            return f"`{name}` is not lowercase snake_case"
        if part in _RESERVED:
            return f"`{name}` uses the reserved word `{part}`"
    return None


def _excluded(sig) -> bool:
    return sig.kind in _EXCLUDED_SIGNALS or sig.shape == "excluded"


def _signal_label(sig) -> str:
    return sig.kind + (f":{sig.shape}" if sig.shape else "")


def _signal_questions(sig) -> list[str]:
    shape = sig.shape or ""
    if sig.kind == "bracket" or sig.kind in ("underscore_blank", "highlight"):
        return {
            "blank": ["Q4", "Q6", "Q8"],
            "default": ["Q4", "Q6"],
            "alternatives": ["Q1", "Q7"],
            "optional": ["Q1", "Q2"],
            "drafting_note": [],
        }.get(shape, ["Q4", "Q6"])
    if sig.kind == "defined_term":
        return ["Q5"]
    if sig.kind in ("drafting_note", "comment", "footnote"):
        return []
    return ["Q4"]


def _overlaps(a: list[int], b: list[int]) -> bool:
    if a[0] == a[1] or b[0] == b[1]:
        return a[0] == b[0] or (b[0] <= a[0] < b[1]) or (a[0] <= b[0] < a[1])
    return a[0] < b[1] and b[0] < a[1]


# --- S2 code part -------------------------------------------------------------


def signal_candidates(models) -> list:
    """Candidates from the base's signals (citations and cross-references
    excluded)."""
    from coquill_engine.schema.authoring import Candidate, Evidence

    base = models[0]
    single = len(models) == 1
    out = []
    for p in base.paragraphs:
        for sig in p.signals:
            if _excluded(sig):
                continue
            span = list(sig.span)
            out.append(
                Candidate(
                    id="",
                    paragraph_id=p.id,
                    span=span,
                    text=p.text[span[0] : span[1]],
                    basis="signal",
                    evidence=[
                        Evidence(
                            base.source_id,
                            p.id,
                            p.text[span[0] : span[1]],
                            _signal_label(sig),
                        )
                    ],
                    single_source=single,
                )
            )
    return out


def compute_candidates(models):
    """-> CandidateSet: alignment (several sources) plus the base's signals.
    A signal overlapping a difference adds its evidence to that candidate."""
    from coquill_engine.authoring.align import align
    from coquill_engine.schema.authoring import CandidateSet

    if len(models) > 1:
        cs = align(models)
    else:
        cs = CandidateSet(sources=[models[0].source_id])
    sigs = signal_candidates(models)
    for sc in sigs:
        hit = None
        for c in cs.candidates:
            if c.paragraph_id != sc.paragraph_id:
                continue
            if (c.basis == "diff" and _overlaps(c.span, sc.span)) or (
                c.basis == "signal" and c.span == sc.span
            ):
                hit = c
                break
        if hit is not None:
            hit.evidence.extend(sc.evidence)
        else:
            cs.candidates.append(sc)
    order = {p.id: k for k, p in enumerate(models[0].paragraphs)}
    rank = {"repeat": 0, "presence": 1, "diff": 2, "signal": 3}
    cs.candidates.sort(
        key=lambda c: (order.get(c.paragraph_id, 10**9), c.span[0], rank[c.basis])
    )
    for n, c in enumerate(cs.candidates, 1):
        c.id = f"C{n:03d}"
    return cs


def _group_of(cs, cand) -> dict | None:
    for rec in cs.alignment:
        for g in rec.get("groups", []):
            if g["base_paragraphs"] and g["base_paragraphs"][0] == cand.paragraph_id:
                return g
    return None


def _row_from_candidate(cand, cs, models, row_id: str):
    from coquill_engine.schema.authoring import ProposalRow
    from coquill_engine.schema.common import SourceLocation, Story

    paras = _para_index(models[:1])
    p = paras.get(cand.paragraph_id)
    if p is not None:
        loc = p.location
        where = SourceLocation(
            part=loc.part,
            story=loc.story,
            paragraph=loc.paragraph,
            path=loc.path,
            span=list(cand.span),
            excerpt=_context(p.text, cand.span, quote_words(cand.text, 4) or "…"),
            source_id=models[0].source_id,
        )
    else:
        where = SourceLocation(
            part="word/document.xml",
            story=Story.BODY,
            span=list(cand.span),
            excerpt="(end of document)",
            source_id=models[0].source_id,
        )
    occurrences: list[str] = []
    questions: list[str] = []
    if cand.basis == "presence":
        present = [
            e.paragraph_id
            for e in cand.evidence
            if e.signal == "present" and e.source_id == models[0].source_id
        ]
        occurrences = present
        questions = ["Q1", "Q2"]
        quote = (
            quote_words(cand.text)
            if cand.text
            else "(absent from the base) "
            + (
                quote_words(
                    " / ".join(e.text for e in cand.evidence if e.signal == "present")
                )
            )
        )
    elif cand.basis == "repeat":
        g = _group_of(cs, cand)
        occurrences = list(g["base_paragraphs"]) if g else [cand.paragraph_id]
        questions = ["Q1", "Q4"]
        quote = quote_words(cand.text)
    else:
        lit = cand.text
        occurrences = occurrence_list(lit, models[0].paragraphs, cand.paragraph_id)
        if cand.basis == "diff":
            questions = ["Q1", "Q4", "Q6"]
        for e in cand.evidence:
            if e.signal and e.signal not in ("present", "absent", "repeat"):
                kind, _, shape = e.signal.partition(":")
                from coquill_engine.schema.authoring import Signal

                questions += _signal_questions(
                    Signal(kind=kind, span=[], text="", shape=shape or None)
                )
        if len(occurrences) > 1:
            questions.append("Q5")
        quote = quote_words(lit) if lit else "(insertion point)"
    return ProposalRow(
        id=row_id,
        where=where,
        quote=quote,
        evidence=list(cand.evidence),
        occurrences=occurrences,
        questions=sorted(set(questions)),
        proposed_by="code",
        single_source=cand.single_source,
        candidate_ids=[cand.id],
    )


def _mark_linked_values(table) -> None:
    """Q3 for rows whose values per source equal another row's (spike 1:
    the agreement date equals the client's signature date in both drafts)."""
    sig: dict[tuple, list] = {}
    for row in table.rows:
        vals = tuple(
            sorted((e.source_id, e.text) for e in row.evidence if e.signal is None)
        )
        if len(vals) >= 2 and all(v[1] for v in vals):
            sig.setdefault(vals, []).append(row)
    for rows in sig.values():
        if len(rows) > 1:
            for row in rows:
                if "Q3" not in row.questions:
                    row.questions = sorted(set(row.questions) | {"Q3"})


def _next_row_id(table) -> str:
    n = max((int(r.id[1:]) for r in table.rows), default=0)
    return f"R{n + 1:03d}"


def build_candidates(ws):
    """S2 code part: signals + alignment -> candidates.json.

    Also creates or refreshes proposal.json (one ``unknown`` row per
    candidate; existing rows keep their ids and decisions) and proposal.md.
    Several sources sharing too little with the base stop with SRC009
    (``RefusedDocument``): nothing is written. Returns ``(CandidateSet,
    ProposalTable)``."""
    from coquill_engine.authoring.align import share_findings
    from coquill_engine.errors import RefusedDocument
    from coquill_engine.schema._base import dumps, to_jsonable
    from coquill_engine.schema.authoring import ProposalTable

    models = load_models(ws)
    if not models:
        from coquill_engine.errors import StateConflict

        raise StateConflict("the workspace has no usable source")
    cs = compute_candidates(models)
    names = {s.source_id: s.original_name for s in ws_record(ws).sources}
    stops = share_findings(cs, names)
    if stops:
        raise RefusedDocument(
            "; ".join(f.message for f in stops),
            hint="Use precedents of the same form (hard rule 6).",
            details={
                "findings": [to_jsonable(f) for f in stops],
                "gaps": [
                    {"field": f.subject, "reason": "SRC009 " + f.message} for f in stops
                ],
            },
        )
    _write(ws_dir(ws) / "candidates.json", dumps(cs))

    path = ws_dir(ws) / "proposal.json"
    table = load_table(ws) if path.is_file() else ProposalTable()
    if path.is_file():
        table.revision += 1
    by_place = {}
    for row in table.rows:
        by_place[
            (
                row.evidence[0].paragraph_id if row.evidence else "",
                tuple(row.where.span or []),
                basis_of(row),
            )
        ] = row
    seen = set()
    for cand in cs.candidates:
        key = (cand.paragraph_id, tuple(cand.span), cand.basis)
        row = by_place.get(key)
        if row is None or key in seen:
            fresh = _row_from_candidate(cand, cs, models, _next_row_id(table))
            table.rows.append(fresh)
        else:
            fresh = _row_from_candidate(cand, cs, models, row.id)
            if row.evidence != fresh.evidence or row.occurrences != fresh.occurrences:
                row.evidence, row.occurrences = fresh.evidence, fresh.occurrences
                if row.decision is not None:
                    row.changed = True
            row.candidate_ids = [cand.id]
            row.questions = sorted(set(row.questions) | set(fresh.questions))
        seen.add(key)
    live = {c.id for c in cs.candidates}
    for row in table.rows:
        if row.proposed_by == "code" and not set(row.candidate_ids) & live:
            if row.decision is not None:
                row.changed = True  # the difference it came from has gone
    _mark_linked_values(table)
    save_table(ws, table, models)
    return cs, table


# --- S2 model part ------------------------------------------------------------


def _line(lineno: int, path: str, status: str, reason: str | None = None):
    from coquill_engine.schema.response import LineResult

    return LineResult(lineno=lineno, path=path, status=status, reason=reason)


def _evidence_at(models, cs, pid: str, span: list[int]) -> list:
    """Evidence from signals or candidates overlapping ``span``."""
    from coquill_engine.schema.authoring import Evidence

    out = []
    p = _para_index(models[:1]).get(pid)
    if p is not None:
        for sig in p.signals:
            if not _excluded(sig) and _overlaps(list(sig.span), span):
                out.append(
                    Evidence(
                        models[0].source_id,
                        pid,
                        p.text[sig.span[0] : sig.span[1]],
                        _signal_label(sig),
                    )
                )
    if cs is not None:
        for c in cs.candidates:
            if c.paragraph_id == pid and _overlaps(c.span, span):
                out.extend(e for e in c.evidence if e not in out)
    return out


def record_proposals(ws, body: dict, *, now: str):
    """S2 model part: rows from the model's YAML; proposed_by=model.

    Returns ``(table, lines)`` where ``lines`` are ``LineResult`` per body
    row (accepted or rejected with a reason). Nothing here sets a decision.
    """
    from coquill_engine.errors import GrammarError
    from coquill_engine.schema.authoring import (
        GATE1_QUESTIONS,
        ROW_CLASSES,
        Evidence,
        ProposalRow,
    )
    from coquill_engine.schema.common import FieldType, SourceLocation

    if not isinstance(body, dict) or not isinstance(body.get("rows"), list):
        raise GrammarError("the proposal body needs `rows:`, a list of rows")
    extra = set(body) - {"rows", "turn"}
    if extra:
        raise GrammarError(f"unknown keys in the proposal body: {sorted(extra)}")
    models = load_models(ws)
    table = load_table(ws)
    cs = load_candidates(ws)
    by_cand = {c: r for r in table.rows for c in r.candidate_ids}
    by_id = {r.id: r for r in table.rows}
    paras = _para_index(models[:1])
    types = {t.value for t in FieldType}
    lines = []
    revised = False

    for n, item in enumerate(body["rows"], 1):
        label = f"rows[{n}]"
        if not isinstance(item, dict):
            lines.append(_line(n, label, "rejected", "a row must be a mapping"))
            continue
        label = str(item.get("candidate") or item.get("where") or label)
        bad = set(item) - _ROW_KEYS
        if bad & _DECIDING_KEYS:
            lines.append(
                _line(
                    n,
                    label,
                    "rejected",
                    f"{sorted(bad & _DECIDING_KEYS)}: only the author decides, and "
                    "the model never drafts an option's wording (hard rule 1)",
                )
            )
            continue
        if bad:
            lines.append(_line(n, label, "rejected", f"unknown keys {sorted(bad)}"))
            continue
        klass = item.get("class")
        if klass is not None and klass not in ROW_CLASSES:
            lines.append(
                _line(
                    n,
                    label,
                    "rejected",
                    f"class {klass!r} is not one of {', '.join(ROW_CLASSES)}",
                )
            )
            continue
        name = item.get("name")
        if name is not None:
            problem = name_problem(name)
            if problem:
                lines.append(_line(n, label, "rejected", problem))
                continue
        ftype = item.get("type")
        if ftype is not None and ftype not in types:
            lines.append(_line(n, label, "rejected", f"type {ftype!r} is unknown"))
            continue
        qs = item.get("questions", [])
        if not isinstance(qs, list) or any(q not in GATE1_QUESTIONS for q in qs):
            lines.append(
                _line(n, label, "rejected", "questions must be a list of Q1..Q8")
            )
            continue
        linked = item.get("linked_to", [])
        if not isinstance(linked, list):
            lines.append(_line(n, label, "rejected", "linked_to must be a list"))
            continue
        linked_ids = []
        for ref in linked:
            target = by_id.get(ref) or by_cand.get(ref)
            if target is None:
                break
            linked_ids.append(target.id)
        if len(linked_ids) != len(linked):
            lines.append(
                _line(n, label, "rejected", f"linked_to names an unknown row: {linked}")
            )
            continue
        when_absent = item.get("when_absent")
        if when_absent is not None and when_absent not in _WHEN_ABSENT:
            lines.append(
                _line(n, label, "rejected", "when_absent is nothing or author_wording")
            )
            continue

        # find or make the row
        row = None
        if "candidate" in item:
            row = by_cand.get(item["candidate"])
            if row is None:
                lines.append(
                    _line(n, label, "rejected", f"no candidate {item['candidate']!r}")
                )
                continue
        elif isinstance(item.get("where"), dict):
            w = item["where"]
            pid, span = w.get("paragraph"), w.get("span")
            p = paras.get(pid)
            try:
                span = [int(span[0]), int(span[1])]
            except (TypeError, ValueError, IndexError, KeyError):
                span = None
            if p is None or span is None:
                lines.append(
                    _line(
                        n,
                        label,
                        "rejected",
                        "where needs a base paragraph id and a span [start, end]",
                    )
                )
                continue
            if not (0 <= span[0] < span[1] <= len(p.text)):
                lines.append(
                    _line(
                        n,
                        label,
                        "rejected",
                        f"span {span} is outside the paragraph's text",
                    )
                )
                continue
            for r in table.rows:
                if r.where.span == span and pid in [
                    e.paragraph_id for e in r.evidence[:1]
                ]:
                    row = r
                    break
            if row is None:
                literal = p.text[span[0] : span[1]]
                evidence = _evidence_at(models, cs, pid, span)
                if not evidence:
                    why = (
                        "no evidence: from a single precedent only spans that carry a signal are proposed"
                        if len(models) == 1
                        else "no evidence: no signal or difference between the sources at this span"
                    )
                    lines.append(_line(n, label, "rejected", why))
                    continue
                loc = p.location
                row = ProposalRow(
                    id=_next_row_id(table),
                    where=SourceLocation(
                        part=loc.part,
                        story=loc.story,
                        paragraph=loc.paragraph,
                        path=loc.path,
                        span=span,
                        excerpt=_context(p.text, span, quote_words(literal, 4)),
                        source_id=models[0].source_id,
                    ),
                    quote=quote_words(literal),
                    evidence=evidence,
                    occurrences=occurrence_list(literal, models[0].paragraphs, pid),
                    questions=["Q4", "Q6"],
                    proposed_by="model",
                    single_source=len(models) == 1,
                )
                table.rows.append(row)
                by_id[row.id] = row
        else:
            lines.append(
                _line(n, label, "rejected", "a row needs `candidate:` or `where:`")
            )
            continue

        # uniqueness of proposed names (linked rows may share one)
        if name is not None:
            clash = [
                r.id
                for r in table.rows
                if r is not row
                and r.proposed_name == name
                and r.id not in linked_ids
                and row.id not in r.linked_to
            ]
            if clash:
                lines.append(
                    _line(
                        n,
                        label,
                        "rejected",
                        f"name `{name}` is already proposed for {', '.join(clash)}; link the rows or choose another name",
                    )
                )
                continue

        before = (
            row.klass,
            row.proposed_name,
            row.type,
            row.format,
            row.linked_to,
            row.when_absent,
            row.question,
            list(row.questions),
        )
        if klass is not None:
            row.klass = klass
        if name is not None:
            row.proposed_name = name
        if ftype is not None:
            row.type = FieldType(ftype)
        if item.get("format") is not None:
            row.format = str(item["format"])
        if item.get("question") is not None:
            row.question = str(item["question"])
        if linked:
            row.linked_to = linked_ids
        if when_absent is not None:
            row.when_absent = when_absent
        row.questions = sorted(set(row.questions) | set(qs))
        if row.proposed_by == "code":
            row.proposed_by = "model"
        after = (
            row.klass,
            row.proposed_name,
            row.type,
            row.format,
            row.linked_to,
            row.when_absent,
            row.question,
            list(row.questions),
        )
        if before != after:
            revised = True
            if row.decision is not None:
                row.changed = True
        lines.append(_line(n, row.id, "accepted"))
    if revised:
        table.revision += 1
    save_table(ws, table, models)
    return table, lines


# --- S3 decisions -------------------------------------------------------------


def record_decisions(ws, body: dict, *, by: str, now: str):
    """S3: one decision per row id; marks changed rows.

    Returns ``(table, lines)``. Keys must be existing row ids; ``all``, ``*``,
    ranges or lists are rejected (no bulk accept)."""
    from coquill_engine.errors import GrammarError
    from coquill_engine.schema.authoring import GATE1_QUESTIONS, ROW_CLASSES, Decision
    from coquill_engine.schema.common import FieldType

    if not isinstance(body, dict):
        raise GrammarError("the decision body must be a mapping")
    extra = set(body) - {"decisions", "by", "turn", "add"}
    if extra:
        raise GrammarError(
            f"unknown keys {sorted(extra)}: decisions go under `decisions:`, one per row id"
        )
    adds = body.get("add", [])
    if not isinstance(adds, list):
        raise GrammarError("`add:` is a list of rows the author adds")
    decisions = body.get("decisions", {} if adds else None)
    if not isinstance(decisions, dict):
        raise GrammarError(
            "`decisions:` must map each row id to its decision (there is no accept-all)"
        )
    if not by or not str(by).strip():
        raise GrammarError("the decision body needs `by: <author name>`")
    models = load_models(ws)
    table = load_table(ws)
    by_id = {r.id: r for r in table.rows}
    types = {t.value for t in FieldType}
    lines = []
    items = list(decisions.items())
    added: list[str] = []
    for k, item in enumerate(adds, 1):
        row, value = _author_row(item, models, table)
        if row is None:
            lines.append(_line(len(items) + k, f"add[{k}]", "rejected", value))
            continue
        table.rows.append(row)
        by_id[row.id] = row
        added.append(row.id)
        items.append((row.id, value))
    for n, (key, value) in enumerate(items, 1):
        if not isinstance(key, str) or not _ROW_ID.match(key):
            lines.append(
                _line(
                    n,
                    str(key),
                    "rejected",
                    "one decision per row id (R001...); no wildcard, range or `all`",
                )
            )
            continue
        row = by_id.get(key)
        if row is None:
            lines.append(_line(n, key, "rejected", "no such row"))
            continue
        if isinstance(value, str):
            value = {"action": value}
        if not isinstance(value, dict):
            lines.append(
                _line(
                    n,
                    key,
                    "rejected",
                    "a decision is accept, reject, or a mapping with action",
                )
            )
            continue
        bad = set(value) - _DECISION_KEYS
        if bad:
            lines.append(_line(n, key, "rejected", f"unknown keys {sorted(bad)}"))
            continue
        action = value.get("action")
        if action not in ("accept", "reject", "rename"):
            lines.append(
                _line(n, key, "rejected", "action is accept, reject or rename")
            )
            continue
        name = value.get("name")
        if action == "rename" and name is None:
            lines.append(_line(n, key, "rejected", "rename needs name"))
            continue
        if name is not None and name_problem(name):
            lines.append(_line(n, key, "rejected", name_problem(name)))
            continue
        klass = value.get("class")
        if klass is not None and klass not in ROW_CLASSES:
            lines.append(
                _line(
                    n,
                    key,
                    "rejected",
                    f"class {klass!r} is not one of {', '.join(ROW_CLASSES)}",
                )
            )
            continue
        if klass == "unknown" and action != "reject":
            lines.append(
                _line(n, key, "rejected", "a row cannot be accepted as unknown")
            )
            continue
        ftype = value.get("type")
        if ftype is not None and ftype not in types:
            lines.append(_line(n, key, "rejected", f"type {ftype!r} is unknown"))
            continue
        wording = value.get("wording", {})
        if not isinstance(wording, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in wording.items()
        ):
            lines.append(
                _line(n, key, "rejected", "wording maps each branch to its text")
            )
            continue
        if any(tok in v for v in wording.values() for tok in _JINJA):
            lines.append(
                _line(n, key, "rejected", "wording may not contain template tags")
            )
            continue
        origin = value.get("wording_origin")
        if origin is not None and origin not in _ORIGINS:
            lines.append(
                _line(n, key, "rejected", "wording_origin is author or model_accepted")
            )
            continue
        answers = _answers(value.get("answers", {}))
        if answers is None:
            lines.append(
                _line(n, key, "rejected", "answers map Q1..Q8 to the author's answer")
            )
            continue
        if ftype is not None:
            row.type = FieldType(ftype)
        row.decision = Decision(
            action=action,
            by=str(by),
            at=now,
            name=name,
            klass=klass,
            wording=dict(wording),
            wording_origin=origin,
            answers=answers,
        )
        row.changed = False
        lines.append(_line(n, key, "accepted"))
    # an added row whose decision line was rejected is not kept undecided
    table.rows = [r for r in table.rows if not (r.id in added and r.decision is None)]
    save_table(ws, table, models)
    return table, lines


#: keys of a row the author adds at S3 (``author decide`` body, ``add:``)
_ADD_KEYS = {
    "where",
    "text",
    "class",
    "name",
    "type",
    "format",
    "question",
    "linked_to",
    "wording",
    "wording_origin",
    "answers",
}


def _author_row(item, models, table):
    """An author-added row -> ``(ProposalRow, decision value)``, or
    ``(None, reason)``. The row's evidence is the author's own selection, the
    text of the base at ``where``, checked against ``text`` when a span is
    given; it is recorded ``proposed_by: author`` and decided at once."""
    from coquill_engine.schema.authoring import Evidence, ProposalRow
    from coquill_engine.schema.common import SourceLocation

    if not isinstance(item, dict):
        return None, "an added row is a mapping"
    bad = set(item) - _ADD_KEYS
    if bad:
        return None, f"unknown keys {sorted(bad)}"
    where = item.get("where")
    if not isinstance(where, dict) or "paragraph" not in where:
        return None, "an added row needs where: {paragraph: <id>, span: [start, end]}"
    pid = where["paragraph"]
    p = _para_index(models[:1]).get(pid)
    if p is None:
        return None, f"{pid} is not a paragraph of the base"
    if where.get("span") is None:
        span = list(_trim_span(p.text, 0, len(p.text)))
        if "text" in item and item["text"] != p.text[span[0] : span[1]]:
            return None, f"text does not match {pid}"
    else:
        try:
            span = [int(where["span"][0]), int(where["span"][1])]
        except (TypeError, ValueError, IndexError, KeyError):
            return None, "span is [start, end]"
        if not (0 <= span[0] < span[1] <= len(p.text)):
            return None, f"span {span} is outside {pid} ({len(p.text)} characters)"
        if "text" not in item:
            return None, "an added span needs text: the words selected, to check it"
        found = p.text[span[0] : span[1]]
        if item["text"] != found:
            return None, (
                f"text does not match {pid} [{span[0]}:{span[1]}], "
                f"which reads {found!r}"
            )
    if not p.text[span[0] : span[1]].strip():
        return None, "the selection is empty"
    for r in table.rows:
        if r.evidence and r.evidence[0].paragraph_id == pid and r.where.span == span:
            return None, f"{r.id} already covers this span; decide that row"
    literal = p.text[span[0] : span[1]]
    klass = item.get("class")
    if klass is None or klass == "unknown":
        return None, "an added row needs its class"
    links = item.get("linked_to", [])
    ids = {r.id for r in table.rows}
    if not isinstance(links, list) or any(x not in ids for x in links):
        return None, "linked_to names rows by id"
    loc = p.location
    row = ProposalRow(
        id=_next_row_id(table),
        where=SourceLocation(
            part=loc.part,
            story=loc.story,
            paragraph=loc.paragraph,
            path=loc.path,
            span=span,
            excerpt=_context(p.text, span, quote_words(literal, 4)),
            source_id=models[0].source_id,
        ),
        quote=quote_words(literal),
        klass=str(klass),
        proposed_name=item.get("name"),
        format=item.get("format"),
        evidence=[Evidence(models[0].source_id, pid, literal, "author")],
        occurrences=occurrence_list(literal, models[0].paragraphs, pid),
        linked_to=list(links),
        question=item.get("question"),
        proposed_by="author",
        single_source=len(models) == 1,
    )
    if len(row.occurrences) > 1:
        row.questions = ["Q5"]
    value = {"action": "accept", "class": klass}
    for key in ("name", "type", "wording", "wording_origin", "answers"):
        if key in item:
            value[key] = item[key]
    return row, value


def _trim_span(text: str, s: int, e: int) -> tuple[int, int]:
    while s < e and text[s].isspace():
        s += 1
    while e > s and text[e - 1].isspace():
        e -= 1
    return s, e


def added_rows(table) -> list:
    """Rows the author added at S3 (the miss rate's numerator)."""
    return [r for r in table.rows if r.proposed_by == "author"]


def miss_rate_line(table) -> str:
    n = len(table.rows)
    a = len(added_rows(table))
    rate = f"{a / n:.0%}" if n else "0%"
    return f"author-added rows: {a} of {n} ({rate} miss rate)"


# --- Gate 1 -------------------------------------------------------------------


def effective_class(row) -> str:
    if row.decision is None:
        return "unknown"
    if row.decision.action == "reject":
        return "rejected"
    return row.decision.klass or row.klass


def effective_name(row) -> str | None:
    if row.decision is not None and row.decision.name:
        return row.decision.name
    return row.proposed_name


def basis_of(row) -> str:
    sigs = {e.signal for e in row.evidence}
    if "repeat" in sigs:
        return "repeat"
    if sigs & {"present", "absent"}:
        return "presence"
    if len({e.source_id for e in row.evidence}) > 1:
        return "diff"
    return "signal"


def required_questions(row) -> list[str]:
    klass = effective_class(row)
    req = set(row.questions)
    if klass == "variable":
        req |= {"Q4", "Q6"}
        if row.type is not None and row.type.value == "choice":
            req.add("Q7")
    elif klass == "option":
        req |= {"Q1", "Q2"}
    elif klass == "rejected":
        return []
    elif klass == "artefact":
        diff = not row.single_source and basis_of(row) in ("diff", "presence", "repeat")
        return ["Q1"] if diff else []
    elif klass == "one_off":
        req = {q for q in req if q in ("Q1", "Q2")}
    return sorted(req)


def _branches(row) -> list[str] | None:
    """Branch keys an option must word: true/false, or a choice's keys."""
    if row.type is not None and row.type.value == "choice":
        return None  # any keys, at least two
    return ["false", "true"]


def gate1(ws):
    """-> (passed: bool, findings); on pass writes plan.json (TagPlan).

    ``findings`` are dicts ``{"field": <row id>, "reason": ...}`` (the
    ``gaps`` shape the text formatter prints); there are no Gate 1 lint codes.
    """
    from coquill_engine.schema._base import dumps
    from coquill_engine.schema.authoring import TagPlan

    models = load_models(ws)
    table = load_table(ws)
    base = models[0]
    paras = _para_index(models[:1])
    gaps: list[dict] = []

    def fail(row, reason: str) -> None:
        gaps.append({"field": row.id, "reason": reason})

    accepted_names: dict[str, list] = {}
    loops = accepted_loops(table)
    for row in table.rows:
        if not row.evidence:
            fail(row, "no evidence")
        if row.decision is None:
            fail(row, f"no decision (class {row.klass})")
            continue
        if row.changed:
            fail(row, "changed since your decision; decide it again")
        klass = effective_class(row)
        if klass == "rejected":
            continue  # the author's call: the text stays exactly as it is
        if klass == "unknown":
            fail(row, "class is unknown: say variable, option, one_off or artefact")
            continue
        d = row.decision
        if (
            klass in ("option", "artefact")
            and not row.single_source
            and basis_of(row) in ("diff", "presence", "repeat")
            and d.klass != klass
        ):
            fail(
                row,
                f"a difference between precedents is {klass} only when you say so: "
                f"decide it with class: {klass} (hard rule 2)",
            )
        if klass in ("variable", "option"):
            name = effective_name(row)
            problem = name_problem(name)
            if problem:
                fail(row, problem)
            else:
                accepted_names.setdefault(name, []).append(row)
        if _bracket_signals(row) and any(
            ch in text for text in d.wording.values() for ch in "[]"
        ):
            fail(row, "branch wording keeps the form's square brackets")
        if klass == "option":
            keys = _branches(row)
            given = set(d.wording)
            if keys is None:
                if len(given) < 2:
                    fail(row, "a choice option needs wording for at least two branches")
            elif set(keys) - given:
                fail(
                    row,
                    "an option needs wording for every branch: "
                    + ", ".join(sorted(set(keys) - given))
                    + ' ("" for nothing)',
                )
            if _added_wording(row, paras) and d.wording_origin not in _ORIGINS:
                fail(
                    row, "added wording needs wording_origin: author or model_accepted"
                )
        if klass in ("variable", "option", "artefact"):
            basis = basis_of(row)
            if basis == "presence" and not _present_in_base(row, base):
                fail(
                    row,
                    "this block is only in another source; tagging cannot insert it "
                    "(reject it, or make the source that has it the base)",
                )
            elif (
                basis == "presence"
                and klass in ("option", "artefact")
                and not removable(
                    base.paragraphs,
                    [
                        e.paragraph_id
                        for e in row.evidence
                        if e.signal == "present" and e.source_id == base.source_id
                    ],
                )
            ):
                fail(
                    row,
                    "this block is every paragraph of its table cell, header, footer "
                    "or note, which Word requires to keep a paragraph: it cannot be "
                    "an option or removed",
                )
            elif basis == "presence" and klass == "variable":
                fail(
                    row, "a paragraph block is an option or an artefact, not a variable"
                )
            elif basis == "repeat" and klass != "variable":
                fail(row, "a repeated group is accepted as a variable (a list)")
            if klass == "option" and basis == "presence":
                block = [
                    e.text
                    for e in row.evidence
                    if e.signal == "present" and e.source_id == base.source_id
                ]
                if d.wording.get("true", "") not in ("", *block[:1], "\n".join(block)):
                    fail(
                        row,
                        "the true branch of a paragraph block is the block itself "
                        "(give its first paragraph, or leave it empty)",
                    )
            if (
                klass == "option"
                and basis == "presence"
                and str(d.wording.get("false", "")).strip()
                and not _block_when_false(row, base)
            ):
                fail(
                    row,
                    "wording for the absent branch of a paragraph block cannot be "
                    "planned yet; answer nothing, or decide the wording inline",
                )
            name = effective_name(row) or ""
            if "." in name and name.split(".")[0] not in loops:
                fail(
                    row,
                    f"`{name}`: `{name.split('.')[0]}` is not an accepted repeated group",
                )
        for q in required_questions(row):
            if not str(d.answers.get(q, "")).strip():
                fail(row, f"{q} not answered: {_q_text(q)}")
            elif q == "Q5" and klass == "variable" and q5_value(d.answers[q]) is None:
                fail(
                    row,
                    f"Q5 answer {d.answers[q]!r} is not `{Q5_EVERY}` or `{Q5_ONLY}`",
                )
        if klass == "option" and basis_of(row) not in ("presence", "repeat"):
            texts = _branch_texts(row, paras)
            if len(texts) >= 2 and len(set(texts)) < len(texts):
                same = next(t for t in texts if texts.count(t) > 1)
                fail(
                    row,
                    f"the option's branches would print the same text ({same!r})",
                )
        if row.where.span is not None and row.evidence:
            pid = row.evidence[0].paragraph_id
            p = paras.get(pid)
            if basis_of(row) == "presence" and not _present_in_base(row, base):
                pass  # anchored insertion point
            elif p is None:
                fail(row, f"paragraph {pid} is not in the base")
            elif row.where.span[1] > len(p.text):
                fail(row, "span is outside the base paragraph's text")

    for name, rows in accepted_names.items():
        if len(rows) < 2:
            continue
        ids = {r.id for r in rows}
        for r in rows:
            others = ids - {r.id}
            linked = any(
                o in r.linked_to or r.id in by.linked_to
                for o in others
                for by in rows
                if by.id == o
            )
            if not linked:
                fail(
                    r,
                    f"name `{name}` is used by {', '.join(sorted(others))}; link the rows or rename",
                )

    if not any(
        effective_class(r) in ("variable", "option", "artefact") for r in table.rows
    ):
        gaps.append(
            {
                "field": "(document)",
                "reason": "nothing in the document was accepted as varying: accept "
                "at least one row as a variable, option or artefact (a document in "
                "which nothing varies is not a template)",
            }
        )
    entries = []
    if not gaps:
        entries = plan_entries(table, models, load_candidates(ws))
        planned = {e.row_id for e in entries}
        for row in table.rows:
            if effective_class(row) in ("variable", "option", "artefact"):
                if row.id not in planned:
                    fail(row, "accepted, but nothing in the base can be tagged for it")
        gaps += _overlap_gaps(entries)
        gaps += _scaffolding_gaps(table, entries, paras)
        gaps += _literal_gaps(entries, paras)
    if gaps:
        return False, gaps
    plan = TagPlan(
        base_source_id=base.source_id,
        base_sha256=_base_sha(ws, base),
        entries=entries,
    )
    _write(ws_dir(ws) / "plan.json", dumps(plan))
    return True, []


def _base_sha(ws, base) -> str:
    for s in ws_record(ws).sources:
        if s.source_id == base.source_id and s.sha256:
            return s.sha256
    return base.source_sha256


def file_sha256(path: Path) -> str:
    import hashlib

    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def record_plan_hash(ws, *, now: str) -> str:
    """Called when Gate 1 passes: S3 done with ``inputs_sha256`` = sha256 of
    the plan.json bytes as written, and a ``stage`` event carrying
    ``plan_sha256`` and ``proposal_sha256`` (the decisions it came from)."""
    from coquill_engine.authoring import workspace as wsmod

    plan_sha = file_sha256(ws_dir(ws) / "plan.json")
    table_sha = file_sha256(ws_dir(ws) / "proposal.json")
    wsmod.mark_stage(ws, "S3", "done", now=now, inputs_sha256=plan_sha)
    wsmod.append_event(
        ws_record(ws),
        "stage",
        at=now,
        stage="S3",
        status="done",
        plan_sha256=plan_sha,
        proposal_sha256=table_sha,
    )
    return plan_sha


def verify_plan(ws) -> None:
    """Refuse (``Gate1Blocked``, exit 13) unless ``plan.json`` is exactly the
    plan Gate 1 wrote: S3 done, the file's sha256 equal to
    ``stages["S3"].inputs_sha256``, ``proposal.json`` equal to the decisions
    Gate 1 read (``proposal_sha256`` of the last S3 stage event), and the plan
    equal to the one recomputed from those decisions. Later stages (tag,
    redline, accept, enrich, prove, freeze) call this before using the plan.
    """
    from coquill_engine.errors import Gate1Blocked
    from coquill_engine.schema._base import loads, to_jsonable
    from coquill_engine.schema.authoring import TagPlan

    def refuse(reason: str, **details) -> None:
        raise Gate1Blocked(
            f"plan.json is not the plan Gate 1 wrote: {reason}",
            hint="run `author decide --check` again; never edit plan.json by hand",
            details={"gaps": [{"field": "plan.json", "reason": reason}], **details},
        )

    rec = ws_record(ws)
    st = rec.stages.get("S3")
    path = ws_dir(ws) / "plan.json"
    if st is None or st.status != "done" or not st.inputs_sha256:
        refuse("Gate 1 has not passed")
    if not path.is_file():
        refuse("plan.json is missing")
    if file_sha256(path) != st.inputs_sha256:
        refuse("its hash differs from the one recorded when Gate 1 passed")
    events = [
        e
        for e in rec.events
        if e.kind == "stage"
        and e.data.get("stage") == "S3"
        and e.data.get("proposal_sha256")
    ]
    if not events or events[-1].data.get("plan_sha256") != st.inputs_sha256:
        refuse("no record of the decisions it came from")
    if file_sha256(ws_dir(ws) / "proposal.json") != events[-1].data["proposal_sha256"]:
        refuse("proposal.json changed after Gate 1")
    disk = loads(TagPlan, path.read_text(encoding="utf-8"))
    models = load_models(ws)
    want = plan_entries(load_table(ws), models, load_candidates(ws))
    if disk.base_source_id != models[0].source_id or disk.base_sha256 != _base_sha(
        ws, models[0]
    ):
        refuse("its base differs from the workspace's base")
    for k in range(max(len(want), len(disk.entries))):
        a = to_jsonable(want[k]) if k < len(want) else None
        b = to_jsonable(disk.entries[k]) if k < len(disk.entries) else None
        if a != b:
            row = (b or a)["row_id"]
            refuse(
                f"entry {k + 1} (row {row}) differs from the decisions",
                expected=a,
                found=b,
            )
    if disk.scrub or disk.metadata_decisions:
        refuse("it declares scrub or metadata decisions Gate 1 did not make")


def _answers(raw) -> dict | None:
    """Answers map Q1..Q8 to the author's answer, a string, or to
    ``{answer: ..., quote: ...}`` when the body also carries the author's own
    words (kept as ``Qn.quote``). None when malformed."""
    from coquill_engine.schema.authoring import GATE1_QUESTIONS

    if not isinstance(raw, dict):
        return None
    out: dict[str, str] = {}
    for q, a in raw.items():
        if q not in GATE1_QUESTIONS:
            return None
        if isinstance(a, dict):
            if set(a) - {"answer", "quote"} or not isinstance(a.get("answer"), str):
                return None
            out[q] = a["answer"]
            if isinstance(a.get("quote"), str):
                out[q + ".quote"] = a["quote"]
        elif isinstance(a, str):
            out[q] = a
        else:
            return None
    return out


def _branch_texts(row, paras) -> list[str]:
    """What each branch of an inline option prints (DESIGN §22, RA1): both
    empty -> base words / nothing; one empty -> that side prints nothing."""
    d = row.decision
    if row.type is not None and row.type.value == "choice":
        return [t.strip() for t in d.wording.values()]
    lit = _row_literal(row, paras)
    plain = lit[1:-1] if len(lit) >= 2 and lit[0] == "[" and lit[-1] == "]" else lit
    true, false = d.wording.get("true", ""), d.wording.get("false", "")
    if not true and not false:
        true = plain
    return [true.strip(), false.strip()]


def _q_text(q: str) -> str:
    from coquill_engine.schema.authoring import GATE1_QUESTIONS

    return GATE1_QUESTIONS[q]


def _container(p) -> tuple | None:
    """(part, container path) of a paragraph, from its structural path
    (``document/tbl1/tr2/tc1/p0`` -> the cell); None when the model does not
    say (paragraphs of foot/endnotes and text boxes carry no path)."""
    path = p.location.path
    if not path or "/" not in path or p.in_textbox:
        return None
    return (p.location.part, path.rsplit("/", 1)[0])


def removable(paragraphs, ids) -> bool:
    """True when removing the paragraphs ``ids`` leaves every container they
    sit in (body, table cell, header, footer, note) at least one paragraph.
    Unknown containers count as not removable: the inline form is always
    valid Word, the block form is not where a paragraph is required."""
    ids = set(ids)
    touched = set()
    for p in paragraphs:
        if p.id in ids:
            c = _container(p)
            if c is None:
                return False
            touched.add(c)
    if not touched:
        return False
    kept = {_container(p) for p in paragraphs if p.id not in ids}
    return touched <= kept


def _block_when_false(row, base) -> bool:
    """A paragraph block worded ``{true: "", false: <the block>}``: it prints
    when the option is false (``{%p if not name %}``, DESIGN §24)."""
    d = row.decision
    if d is None or d.wording.get("true", ""):
        return False
    block = [
        e.text
        for e in row.evidence
        if e.signal == "present" and e.source_id == base.source_id
    ]
    false = d.wording.get("false", "")
    return bool(block) and false in (block[0], "\n".join(block))


def _present_in_base(row, base) -> bool:
    return any(
        e.source_id == base.source_id and e.signal == "present" for e in row.evidence
    )


def _row_literal(row, paras) -> str:
    if not row.evidence or row.where.span is None:
        return ""
    p = paras.get(row.evidence[0].paragraph_id)
    if p is None:
        return ""
    s, e = row.where.span
    return p.text[s:e]


def _added_wording(row, paras) -> bool:
    """A non-empty branch that is neither the base literal, one of the
    literal's own alternatives (``[one/two]`` -> ``one``, ``two``) nor one of
    the row's evidence texts is added wording (hard rule 1)."""
    lit = _row_literal(row, paras)
    pieces = {x.strip() for x in re.split(r"[\[\]/]", lit) if x.strip()}
    for text in row.decision.wording.values():
        if not text or text == lit or text.strip() in pieces:
            continue
        if any(text == e.text for e in row.evidence):
            continue
        return True
    return False


#: the closed answers to Q5 (DESIGN §22, RA3)
Q5_EVERY = "every occurrence"
Q5_ONLY = "only this one"


def q5_value(answer) -> str | None:
    """``every occurrence`` or ``only this one`` (case, edge spaces and a
    final full stop ignored); anything else is None, a Gate 1 gap where Q5
    applies."""
    text = str(answer or "").strip().rstrip(".").strip().lower()
    text = re.sub(r"\s+", " ", text)
    return text if text in (Q5_EVERY, Q5_ONLY) else None


def expands_occurrences(answer) -> bool:
    return q5_value(answer) == Q5_EVERY


def find_occurrences(lit: str, text: str) -> list[int]:
    """Start offsets of ``lit`` in ``text`` as a whole word: no letter or
    digit (Unicode) directly before or after the match (DESIGN §22, RA2).
    The one test used wherever occurrences are counted, listed or wrapped."""
    out: list[int] = []
    if not lit:
        return out
    start = 0
    while True:
        k = text.find(lit, start)
        if k < 0:
            return out
        end = k + len(lit)
        before = text[k - 1] if k > 0 else ""
        after = text[end] if end < len(text) else ""
        if not before.isalnum() and not after.isalnum():
            out.append(k)
            start = end
        else:
            start = k + 1


def occurrence_list(lit: str, paragraphs, own: str) -> list[str]:
    """The row's occurrences: one paragraph id per whole-word match (a
    paragraph holding it twice is listed twice), so the count shown at Gate 1
    is the count wrapped on "every occurrence". Literals shorter than three
    characters count only at their own place."""
    if len(lit.strip()) < 3:
        return [own]
    out = [q.id for q in paragraphs for _ in find_occurrences(lit, q.text)]
    return out or [own]


def _occurrence_spans(row, paras, lit: str) -> list[tuple[str, list[int]]]:
    pid = row.evidence[0].paragraph_id
    out = [(pid, list(row.where.span))]
    if lit and expands_occurrences(row.decision.answers.get("Q5", "")):
        for occ in dict.fromkeys(row.occurrences):
            p = paras.get(occ)
            if p is None:
                continue
            for k in find_occurrences(lit, p.text):
                span = [k, k + len(lit)]
                if (occ, span) not in out:
                    out.append((occ, span))
    return out


def _jinja_str(text: str) -> str:
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"


def plan_entries(table, models, cs=None) -> list:
    """Accepted rows -> PlanEntry list (module docstring)."""
    from coquill_engine.schema.authoring import PlanEntry

    base = models[0]
    paras = _para_index(models[:1])
    order = {p.id: k for k, p in enumerate(base.paragraphs)}
    loops = accepted_loops(table)
    owned, owner_rows = owned_instructions(table, paras)
    #: instruction extents their own rows remove: paragraph id -> [(a, z)]
    gone: dict = {}
    for r in table.rows:
        if r.id in owner_rows and effective_class(r) == "artefact":
            a, z = owner_rows[r.id]["remove"]
            gone.setdefault(r.evidence[0].paragraph_id, []).append((a, z))
    entries = []

    def block_literal(ids: list[str]) -> str:
        return "\n".join(paras[i].text for i in ids)

    for row in table.rows:
        klass = effective_class(row)
        if klass not in ("variable", "option", "artefact", "one_off"):
            continue
        if klass == "one_off" and not _bracket_signals(row):
            continue  # a one-off edit keeps the base wording: nothing to tag
        d = row.decision
        origin = d.wording_origin
        basis = basis_of(row)
        name = effective_name(row)
        first_pid = row.evidence[0].paragraph_id if row.evidence else ""
        p = paras.get(first_pid)
        block_ids = [
            e.paragraph_id
            for e in row.evidence
            if e.source_id == base.source_id and e.signal in ("present", "repeat")
        ]
        if basis == "repeat":
            if klass != "variable":
                continue  # reported by gate1 (no entry)
            unit = _unit_size(row, cs)
            units = [block_ids[k : k + unit] for k in range(0, len(block_ids), unit)]
            first = units[0]
            entries.append(
                PlanEntry(
                    row_id=row.id,
                    op="wrap_condition",
                    paragraph_id=first[0],
                    span=[0, len(paras[first[0]].text)],
                    literal=paras[first[0]].text,
                    tag=f"{{%p for item in {name} %}}",
                    expected_paragraph_text=paras[first[0]].text,
                    block="p",
                    end_paragraph_id=first[-1],
                )
            )
            for u in units[1:]:
                entries.append(
                    PlanEntry(
                        row_id=row.id,
                        op="remove_alternative",
                        paragraph_id=u[0],
                        span=[0, len(paras[u[0]].text)],
                        literal=block_literal(u),
                        tag="",
                        expected_paragraph_text=paras[u[0]].text,
                        block="p",
                        end_paragraph_id=u[-1],
                    )
                )
            continue
        if p is None:
            continue
        if basis == "presence":
            if not _present_in_base(row, base) or not block_ids:
                continue  # reported by gate1
            common = dict(
                row_id=row.id,
                paragraph_id=block_ids[0],
                span=[0, len(paras[block_ids[0]].text)],
                expected_paragraph_text=paras[block_ids[0]].text,
                block="p",
                end_paragraph_id=block_ids[-1],
            )
            if klass == "option":
                cond = f"not {name}" if _block_when_false(row, base) else name
                entries.append(
                    PlanEntry(
                        op="wrap_condition",
                        literal=paras[block_ids[0]].text,
                        tag=f"{{%p if {cond} %}}",
                        **common,
                    )
                )
            elif klass == "artefact":
                entries.append(
                    PlanEntry(
                        op="remove_scaffolding",
                        literal=block_literal(block_ids),
                        tag="",
                        **common,
                    )
                )
            continue  # a block accepted as a variable: no entry (gate1)
        s0, e0 = row.where.span
        lit = p.text[s0:e0]
        # the block form only where the paragraph may be removed (DESIGN §25)
        whole = (
            bool(lit.strip())
            and lit.strip() == p.text.strip()
            and removable(models[0].paragraphs, [p.id])
        )
        if row.id in owner_rows and klass == "artefact":
            # an instruction with a row of its own: its whole extent goes
            ins = owner_rows[row.id]
            entries.append(
                PlanEntry(
                    row_id=row.id,
                    op="remove_scaffolding",
                    paragraph_id=p.id,
                    span=list(ins["remove"]),
                    literal=p.text[ins["remove"][0] : ins["remove"][1]],
                    tag="",
                    expected_paragraph_text=p.text,
                )
            )
            continue
        brackets, extras = scaffolding(p, [s0, e0], owned)
        inner = _inner(lit, s0, brackets)
        # scaffolding right after the row (a footnote marker) goes with it
        # when the whole span is removed or replaced
        e1 = e0
        rest = []
        for x in extras:
            if x[0] == e1:
                e1 = x[1]
            else:
                rest.append(x)
        # the text after the row resumes past an instruction its own row removes
        nxt = e1
        for a, z in gone.get(p.id, ()):
            if a == e1:
                nxt = z

        def remove(span, rid=row.id, q=p):
            entries.append(
                PlanEntry(
                    row_id=rid,
                    op="remove_scaffolding",
                    paragraph_id=q.id,
                    span=list(span),
                    literal=q.text[span[0] : span[1]],
                    tag="",
                    expected_paragraph_text=q.text,
                )
            )

        if klass == "one_off":
            # a bracket kept as fixed wording: the form's scaffolding goes
            for span in brackets + extras:
                remove(span)
            continue
        if klass == "artefact":
            for span in extras if whole else rest:
                remove(span)
            if whole:
                entries.append(
                    PlanEntry(
                        row_id=row.id,
                        op="remove_scaffolding",
                        paragraph_id=first_pid,
                        span=[0, len(p.text)],
                        literal=p.text,
                        tag="",
                        expected_paragraph_text=p.text,
                        block="p",
                        end_paragraph_id=first_pid,
                    )
                )
            else:
                main, more, _ = _placement(p, s0, e0, e1, True, nxt)
                for span in [main] + more:
                    remove(span)
            continue
        if klass == "option":
            choice = row.type is not None and row.type.value == "choice"
            false = d.wording.get("false", "")
            plain = p.text[inner[0] : inner[1]]
            true = d.wording.get("true", "")
            if not true and not false:
                true = plain  # the default: true prints the base words
            if whole and not choice and bool(true) != bool(false):
                # one side prints nothing: the block form, so that side
                # removes the paragraph with its numbering (DESIGN §24, RC4)
                words = true or false
                cond = name if true else f"not {name}"
                if words.strip() in (lit.strip(), plain.strip()):
                    for span in brackets + extras:
                        remove(span)
                else:  # other words: replace the paragraph's text inline too
                    for span in extras:
                        remove(span)
                    entries.append(
                        PlanEntry(
                            row_id=row.id,
                            op="wrap_variable",
                            paragraph_id=first_pid,
                            span=[s0, e0],
                            literal=lit,
                            tag=words,
                            expected_paragraph_text=p.text,
                            wording_origin=origin or "author",
                        )
                    )
                entries.append(
                    PlanEntry(
                        row_id=row.id,
                        op="wrap_condition",
                        paragraph_id=first_pid,
                        span=[0, len(p.text)],
                        literal=p.text,
                        tag=f"{{%p if {cond} %}}",
                        expected_paragraph_text=p.text,
                        block="p",
                        end_paragraph_id=first_pid,
                    )
                )
                continue
            simple = not choice and not false and true in (lit, plain)
            cond, more, _ = _placement(p, s0, e0, e1, True, nxt)
            if simple and (whole or (not brackets and not more)):
                for span in brackets + extras:
                    remove(span)
                if whole:
                    entries.append(
                        PlanEntry(
                            row_id=row.id,
                            op="wrap_condition",
                            paragraph_id=first_pid,
                            span=[0, len(p.text)],
                            literal=p.text,
                            tag=f"{{%p if {name} %}}",
                            expected_paragraph_text=p.text,
                            block="p",
                            end_paragraph_id=first_pid,
                        )
                    )
                else:
                    # the condition takes one adjoining space, so the empty
                    # branch leaves no doubled space or space before punctuation
                    a, b = cond
                    entries.append(
                        PlanEntry(
                            row_id=row.id,
                            op="wrap_condition",
                            paragraph_id=first_pid,
                            span=[a, b],
                            literal=p.text[a:b],
                            tag=f"{{% if {name} %}}",
                            expected_paragraph_text=p.text,
                        )
                    )
                continue
            if simple:
                true, false = plain, ""
            branches = (
                list(d.wording.items())
                if choice
                else [("true", true), ("false", false)]
            )
            (a, b), more, side = _placement(
                p, s0, e0, e1, any(not text for _, text in branches), nxt
            )

            def pad(text: str) -> str:
                if not text or side is None:
                    return text
                return " " + text if side == "before" else text + " "

            if choice:
                parts = []
                for k, (key, text) in enumerate(branches):
                    kw = "if" if k == 0 else "elif"
                    parts.append(f"{{% {kw} {name} == {_jinja_str(key)} %}}{pad(text)}")
                tag = "".join(parts) + "{% endif %}"
            elif side is not None and bool(true) != bool(false):
                # one side prints nothing: the branches keep the author's exact
                # words and the adjoining space prints only with the words
                tag = f"{{% if {name} %}}{true}"
                if false:
                    tag += "{% else %}" + false
                tag += "{% endif %}"
                cond = name if true else f"not {name}"
                space = f"{{% if {cond} %}} {{% endif %}}"
                tag = space + tag if side == "before" else tag + space
            else:
                tag = f"{{% if {name} %}}{pad(true)}"
                if false:
                    tag += "{% else %}" + pad(false)
                tag += "{% endif %}"
            for span in rest + more:
                remove(span)
            # the whole literal (brackets included) is replaced by the tag
            entries.append(
                PlanEntry(
                    row_id=row.id,
                    op="wrap_variable",
                    paragraph_id=first_pid,
                    span=[a, b],
                    literal=p.text[a:b],
                    tag=tag,
                    expected_paragraph_text=p.text,
                    wording_origin=origin or "author",
                )
            )
            continue
        if not lit:
            continue  # an insertion point cannot hold a variable (gate1)
        head, _, attr = name.partition(".")
        tag = (
            "{{ item." + attr + " }}"
            if attr and head in loops
            else "{{ " + name + " }}"
        )
        for span in extras:
            remove(span)
        for pid, span in _occurrence_spans(row, paras, lit):
            q = paras[pid]
            if pid != first_pid or span != [s0, e0]:
                _, more = scaffolding(q, span, owned)
                for x in more:
                    remove(x, q=q)
            entries.append(
                PlanEntry(
                    row_id=row.id,
                    op="wrap_variable",
                    paragraph_id=pid,
                    span=span,
                    literal=q.text[span[0] : span[1]],
                    tag=tag,
                    expected_paragraph_text=q.text,
                )
            )
    entries.sort(key=lambda e: (order.get(e.paragraph_id, 10**9), e.span[0], e.span[1]))
    return entries


def _bracket_signals(row) -> bool:
    return any((e.signal or "").startswith("bracket:") for e in row.evidence)


def scaffolding(
    p, span: list[int], owned: dict | None = None
) -> tuple[list[list[int]], list[list[int]]]:
    """The form's scaffolding for a row at ``span`` of paragraph ``p``:
    ``(brackets, extras)``. ``brackets`` are the one-character spans of the
    square brackets of every bracket signal (citations and editorial brackets
    excluded) inside ``span``. ``extras`` is scaffolding after the row that
    belongs to it: the extent of a drafting instruction attached to it (see
    :func:`instructions`) unless another row owns that instruction
    (``owned``: paragraph id -> owned extents), else a bare footnote marker
    right after the closing bracket."""
    brackets: list[list[int]] = []
    extras: list[list[int]] = []
    for sig in p.signals:
        if sig.kind != "bracket" or sig.shape == "excluded":
            continue
        a, b = sig.span
        if not (span[0] <= a and b <= span[1]) or b - a < 2:
            continue
        if p.text[a] == "[" and p.text[b - 1] == "]":
            brackets += [[a, a + 1], [b - 1, b]]
    e0 = span[1]
    attached = None
    for ins in instructions(p.text):
        gap = p.text[e0 : ins["start"]]
        if ins["start"] >= e0 and not gap.strip(" *"):
            attached = ins
            break
    taken = set((owned or {}).get(p.id, ()))
    if attached is not None:
        if (attached["start"], attached["end"]) not in taken:
            extras.append(list(attached["remove"]))
    elif e0 < len(p.text) and p.text[e0] == "*" and span[1] - span[0] >= 2:
        if p.text[e0 - 1] == "]":
            extras.append([e0, e0 + 1])  # a footnote marker with no instruction
    return sorted(brackets), sorted(extras)


#: the words of a drafting instruction
_INSTRUCTION_CORE = re.compile(
    r"delete\s+(?:as\s+(?:appropriate|applicable)|whichever\s+is\s+"
    r"(?:not\s+)?(?:applicable|appropriate)|if\s+not\s+(?:applicable|appropriate))",
    re.IGNORECASE,
)
_CLOSE = {"(": ")", "[": "]"}


def instructions(text: str) -> list[dict]:
    """Every drafting instruction in ``text`` with its extent, the one rule
    every removal uses. The extent is the instruction's words, together with:
    its own enclosing brackets (round or square, only as a matching pair);
    sentence punctuation inside those brackets; a ``*`` inside, and the
    matching ``*`` right after a blank's closing bracket that ties it to
    that blank; nothing else. ``remove`` is the extent plus one adjoining
    space (the instruction owns the space between it and the text before
    it). -> ``{"core", "start", "end", "remove"}``."""
    out = []
    for m in _INSTRUCTION_CORE.finditer(text):
        s, e = m.start(), m.end()
        k = s
        while k > 0 and text[k - 1] in " *":
            k -= 1
        star_in = "*" in text[k:s]
        start = s
        j = e
        while j < len(text) and text[j] in " .;":
            j += 1
        if k > 0 and text[k - 1] in _CLOSE and j < len(text):
            if text[j] == _CLOSE[text[k - 1]]:
                start, e = k - 1, j + 1
        elif star_in:
            start = s - len(text[k:s].lstrip(" "))  # the bare "*delete ..."
        if star_in or (start < s and "*" in text[start:s]):
            b = start
            while b > 0 and text[b - 1] == " ":
                b -= 1
            if b > 0 and text[b - 1] == "*" and b > 1 and text[b - 2] == "]":
                start = b - 1
        a, z, _ = _with_space(text, start, e)
        out.append({"core": [s, m.end()], "start": start, "end": e, "remove": [a, z]})
    return out


def owned_instructions(table, paras) -> tuple[dict, dict]:
    """Instructions that a row of their own covers (a bracket signal such as
    ``[delete as appropriate]``, or a row the author added): -> (paragraph
    id -> set of extents, row id -> instruction). That row's decision alone
    governs the instruction; the blank before it never touches it."""
    by_para: dict = {}
    by_row: dict = {}
    for row in table.rows:
        if not row.evidence or row.where.span is None:
            continue
        p = paras.get(row.evidence[0].paragraph_id)
        if p is None:
            continue
        a, b = row.where.span
        for ins in instructions(p.text):
            c0, c1 = ins["core"]
            if a < c1 and c0 < b:
                by_para.setdefault(p.id, set()).add((ins["start"], ins["end"]))
                by_row[row.id] = ins
    return by_para, by_row


def _crosses(p, a: int, b: int) -> bool:
    """A range boundary (comment, bookmark, field) strictly inside [a, b)."""
    for bar in p.barriers:
        x, y = bar.get("span", [None, None])
        if any(k is not None and a < k < b for k in (x, y)):
            return True
    return False


def _placement(p, s0: int, e0: int, e1: int, space: bool, nxt=None):
    """Where a removal or a whole-literal replacement goes, -> (span, extra
    removals, side). ``e1`` > ``e0`` when a footnote marker follows the row;
    with ``space`` one adjoining space goes too (``side`` says which, so an
    inserted branch can carry it back). A span that would cross a range
    boundary stays at ``[s0, e0]`` and the marker and space are removed as
    separate entries."""
    a, b, side = _with_space(p.text, s0, e1, nxt) if space else (s0, e1, None)
    if not _crosses(p, a, b):
        return [a, b], [], side
    more = [[e0, e1]] if e1 > e0 else []
    if side == "before":
        more.append([a, s0])
    elif side == "after":
        more.append([e1, b])
    return [s0, e0], sorted(more), side


def _with_space(
    text: str, s: int, e: int, nxt: int | None = None
) -> tuple[int, int, str | None]:
    """``[s, e)`` with one adjoining space, so removing it (or rendering an
    empty branch there) leaves no doubled space and no space before
    punctuation. ``nxt`` is where the text after the span resumes when the
    neighbouring row right after it is removed too (default ``e``).
    -> (start, end, "before" | "after" | None)."""
    n = e if nxt is None else nxt
    if s > 0 and text[s - 1] == " " and (n == len(text) or text[n] in " .,;:)!?"):
        return s - 1, e, "before"
    if (
        n == e
        and e < len(text)
        and text[e] == " "
        and (s == 0 or text[s - 1] in " (\t")
    ):
        return s, e + 1, "after"
    return s, e, None


def _inner(lit: str, s0: int, brackets: list[list[int]]) -> list[int]:
    """The row's span without its own outer brackets."""
    e0 = s0 + len(lit)
    if [s0, s0 + 1] in brackets and [e0 - 1, e0] in brackets:
        return [s0 + 1, e0 - 1]
    return [s0, e0]


def accepted_loops(table) -> set:
    return {
        effective_name(r)
        for r in table.rows
        if effective_class(r) == "variable" and basis_of(r) == "repeat"
    }


def _unit_size(row, cs) -> int:
    """Paragraphs per unit of a repeated group, from the alignment record."""
    first = next(e.paragraph_id for e in row.evidence if e.signal == "repeat")
    if cs is not None:
        for rec in cs.alignment:
            for g in rec.get("groups", []):
                if g["base_paragraphs"] and g["base_paragraphs"][0] == first:
                    return len(g["unit"])
    return len([e for e in row.evidence if e.signal == "repeat"])


def _scaffolding_gaps(table, entries, paras) -> list[dict]:
    """Every scaffolding character of a bracket row accepted as variable,
    option or artefact must be removed or replaced by some plan entry;
    otherwise the row is refused (the form's brackets would print in every
    document). A rejected bracket row is, by the author's decision, part of
    the text: it is left exactly as it is."""
    gaps = []
    owned, owner_rows = owned_instructions(table, paras)
    for row in table.rows:
        if effective_class(row) not in ("variable", "option", "artefact"):
            continue  # rejected (and one_off) rows are text the author keeps
        if row.id in owner_rows:
            continue  # an instruction's own row: removed by its extent
        if not _bracket_signals(row):
            continue
        p = paras.get(row.evidence[0].paragraph_id) if row.evidence else None
        if p is None or row.where.span is None:
            continue
        brackets, extras = scaffolding(p, row.where.span, owned)
        cover = []
        for e in entries:
            if e.paragraph_id != p.id:
                continue
            if e.block == "p" and e.op in ("remove_scaffolding", "remove_alternative"):
                cover.append([0, len(p.text)])
            elif e.block == "inline" and e.op in (
                "remove_scaffolding",
                "remove_alternative",
                "wrap_variable",
            ):
                cover.append(e.span)
        for a, b in brackets + extras:
            if not any(c[0] <= a and b <= c[1] for c in cover):
                gaps.append(
                    {
                        "field": row.id,
                        "reason": f"the form's {p.text[a:b]!r} at {p.id} [{a}:{b}] "
                        "would stay in the template",
                    }
                )
                break
    return gaps


def _overlap_gaps(entries) -> list[dict]:
    gaps = []
    inline = [e for e in entries if e.block == "inline"]
    for k, a in enumerate(inline):
        for b in inline[k + 1 :]:
            if a.paragraph_id == b.paragraph_id and a.row_id != b.row_id:
                if a.span[0] < b.span[1] and b.span[0] < a.span[1]:
                    gaps.append(
                        {
                            "field": a.row_id,
                            "reason": f"overlaps {b.row_id} in {a.paragraph_id}",
                        }
                    )
    return gaps


def _literal_gaps(entries, paras) -> list[dict]:
    """Every literal equals the base text at its place (a removed paragraph
    block: the block's texts joined by newlines, as package I compares)."""
    gaps = []
    ids = list(paras)
    for e in entries:
        p = paras.get(e.paragraph_id)
        found = None if p is None else p.text[e.span[0] : e.span[1]]
        if (
            p is not None
            and e.block == "p"
            and e.end_paragraph_id in paras
            and e.op in ("remove_alternative", "remove_scaffolding")
        ):
            a, b = ids.index(e.paragraph_id), ids.index(e.end_paragraph_id)
            found = "\n".join(paras[i].text for i in ids[a : b + 1])
        if found != e.literal:
            gaps.append(
                {"field": e.row_id, "reason": f"literal not found at {e.paragraph_id}"}
            )
    return gaps


def name_findings(table) -> list:
    """NAM findings (all warnings or notes) on the accepted names."""
    from coquill_engine.lint.naming import lint_names
    from coquill_engine.schema.common import FieldType
    from coquill_engine.schema.compiled import FieldSpec

    fields = {}
    for row in table.rows:
        if effective_class(row) in ("variable", "option"):
            name = effective_name(row)
            if name and "." not in name and not name_problem(name):
                ftype = row.type or (
                    FieldType.BOOLEAN
                    if effective_class(row) == "option"
                    else FieldType.TEXT
                )
                fields[name] = FieldSpec(name=name, type=ftype)
    return lint_names(fields)


# --- Markdown -----------------------------------------------------------------


def _cell(text: Any, limit: int = 120, escape: bool = True) -> str:
    s = "" if text is None else str(text)
    s = s.replace("\r", " ").replace("\n", " / ")
    if escape:
        s = s.replace("|", "\\|")
    return s if len(s) <= limit else s[: limit - 1] + "…"


_HEADING = re.compile(r"^\s*(\d+)\.?\s+[A-Z]")


def clause_map(table, models) -> dict[str, str]:
    """Row id -> the clause heading it sits under (``1. PARTIES``)."""
    base = models[0]
    heading = "(start)"
    by_pid = {}
    for p in base.paragraphs:
        text = p.text.strip()
        if _HEADING.match(text) and len(text) < 80 and text.split(".")[0].isdigit():
            heading = text
        elif p.style and p.style.lower().startswith(("heading", "title")) and text:
            heading = text
        by_pid[p.id] = heading
    out = {}
    for row in table.rows:
        pid = row.evidence[0].paragraph_id if row.evidence else ""
        out[row.id] = by_pid.get(pid, "(end)")
    return out


_CLASS_ORDER = {"option": 0, "variable": 1, "unknown": 2, "one_off": 3, "artefact": 4}


def ordered_rows(table, clauses: dict[str, str] | None = None) -> list:
    """By clause (document order), structural rows first, then class."""
    first_seen: dict[str, int] = {}
    for k, row in enumerate(table.rows):
        c = (clauses or {}).get(row.id, "")
        first_seen.setdefault(c, k)

    def key(row):
        c = (clauses or {}).get(row.id, "")
        structural = 0 if basis_of(row) in ("repeat", "presence") else 1
        return (first_seen[c], structural, _CLASS_ORDER.get(row.klass, 5), row.id)

    return sorted(table.rows, key=key)


HEADER = [
    "Row",
    "Where",
    "Clause text",
    "Class",
    "Name",
    "Type",
    "Evidence",
    "Occ.",
    "Linked",
    "Questions",
    "By",
    "Decision",
]


def table_rows(
    table,
    clauses=None,
    *,
    page: int | None = None,
    page_size: int = PAGE_SIZE,
    escape: bool = True,
):
    """-> (header + rows as cells, page, pages). ``escape=False`` leaves
    pipes for the response formatter, which escapes table cells itself."""

    def c(x, limit=120):
        return _cell(x, limit, escape)

    rows = ordered_rows(table, clauses)
    pages = max(1, -(-len(rows) // page_size))
    if page is not None:
        page = min(max(1, page), pages)
        rows = rows[(page - 1) * page_size : page * page_size]
    out = [list(HEADER)]
    for r in rows:
        ev = "; ".join(
            f"{e.source_id}: {quote_words(e.text, 6)}"
            + (f" [{e.signal}]" if e.signal else "")
            for e in r.evidence[:3]
        )
        if len(r.evidence) > 3:
            ev += f"; +{len(r.evidence) - 3} more"
        d = r.decision
        dec = "—"
        if d is not None:
            dec = (
                d.action
                + (f" as {d.klass}" if d.klass else "")
                + (f" `{d.name}`" if d.name else "")
            )
            if d.wording_origin:
                dec += f" (wording: {d.wording_origin})"
        if r.changed:
            dec += " CHANGED"
        where = r.evidence[0].paragraph_id if r.evidence else ""
        if r.where.span:
            where += f" [{r.where.span[0]}:{r.where.span[1]}]"
        clause = (clauses or {}).get(r.id)
        text = r.where.excerpt or r.quote
        out.append(
            [
                c(r.id),
                c(where),
                c((clause + ": " if clause else "") + text, 160),
                c(r.klass),
                c(r.proposed_name or ""),
                c(
                    (r.type.value if r.type else "")
                    + (f" ({r.format})" if r.format else "")
                ),
                c(ev, 200),
                c(len(r.occurrences)),
                c(", ".join(r.linked_to)),
                c(" ".join(r.questions) + (f' "{r.question}"' if r.question else "")),
                c(r.proposed_by + (" (single source)" if r.single_source else "")),
                c(dec),
            ]
        )
    return out, (page or 1), pages


def render_markdown(
    table,
    *,
    clauses: dict[str, str] | None = None,
    page: int | None = None,
    page_size: int = PAGE_SIZE,
) -> str:
    """proposal.md: clause with label inline, grouped by clause then class.

    ``page=None`` renders every row (the file); a page number renders that
    page only (the conversation)."""
    from coquill_engine.schema.authoring import GATE1_QUESTIONS

    cells, page_no, pages = table_rows(table, clauses, page=page, page_size=page_size)
    undecided = sum(1 for r in table.rows if r.decision is None or r.changed)
    out = [
        f"# Proposal table (revision {table.revision})",
        "",
        f"{len(table.rows)} rows, {undecided} awaiting a decision. Every row needs its own "
        "decision line (accept, reject or rename); there is no accept-all.",
        "",
    ]
    if page is not None:
        out += [f"Page {page_no}/{pages}.", ""]
    head, *rows = cells
    out.append("| " + " | ".join(head) + " |")
    out.append("|" + "---|" * len(head))
    for r in rows:
        out.append("| " + " | ".join(r) + " |")
    out += ["", "Questions:"]
    out += [f"- {q}: {t}" for q, t in GATE1_QUESTIONS.items()]
    return "\n".join(out) + "\n"
