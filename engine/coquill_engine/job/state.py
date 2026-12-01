"""Derived interview state: reachability, index, asks, cards, progress,
review table (GEN-1, GEN-3, GEN-4). Owner: WP-F. Stdlib only.

:func:`view` is read-only (``status`` calls it); the writes that happen when
review is first reached (defaults, auto-skips, ``job.status``) are done by
``job.apply.settle`` inside ``apply_body`` / ``undo_last_turn``. Both use the
one predicate :func:`review_ready`, which is ``render.checks.completeness``
plus error-severity rules, so "ready for review" here is exactly "finish has
no gaps" there.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from coquill_engine.schema.common import FieldType, Severity
from coquill_engine.schema.compiled import CompiledTemplate, FieldSpec
from coquill_engine.schema.job import (
    JobFile,
    JobStatus,
    SourceKind,
    ValueEntry,
    ValueState,
)
from coquill_engine.schema.lint import Finding
from coquill_engine.schema.response import (
    Ask,
    Card,
    CardOption,
    FieldIndex,
    HiddenField,
    IndexEntry,
    Progress,
    ReviewRow,
    ReviewTable,
)

HEADER_MAX = 24


@dataclass
class InterviewView:
    status: JobStatus
    index: FieldIndex
    hidden: list[HiddenField] = field(default_factory=list)
    asks: list[Ask] = field(default_factory=list)
    cards: list[Card] = field(default_factory=list)
    progress: Progress | None = None
    review: ReviewTable | None = None
    rules: list[Finding] = field(default_factory=list)  # RUL001/RUL002 -> rules:


# ------------------------------------------------------------------ helpers


def _resolve(job: JobFile, compiled: CompiledTemplate) -> Any:
    from coquill_engine.render.context import resolve

    return resolve(job, compiled, mode="gate")


def _ordered(compiled: CompiledTemplate) -> list[str]:
    return compiled.order + [n for n in compiled.fields if n not in compiled.order]


def _rule_findings(job: JobFile, compiled: CompiledTemplate, res: Any) -> list[Finding]:
    from coquill_engine.render.checks import evaluate_rules

    out = []
    for f in evaluate_rules(job, compiled, _resolved=res):
        if f.code == "RUL001" and (f.data or {}).get("acknowledged") is True:
            continue  # an escalation the user already acknowledged
        out.append(f)
    return out


def review_ready(job: JobFile, compiled: CompiledTemplate) -> bool:
    """No gaps for ``finish`` (missing, pending, to confirm, min items, pending
    gate, unacknowledged escalation) and no failed error rule."""
    from coquill_engine.render.checks import completeness, evaluate_rules

    if completeness(job, compiled, draft=False):
        return False
    return not any(
        f.code == "RUL001" and f.severity is Severity.ERROR
        for f in evaluate_rules(job, compiled)
    )


def interview_ready(job: JobFile, compiled: CompiledTemplate) -> bool:
    """Review would be reached as far as the interview can tell: every gap
    ``finish`` sees is on a field the interview shows as hidden (behind an
    unanswered optional gate, which ``completeness`` already treats as
    skipped). Auto-skipping the optionals then makes such a field reachable
    and asked, instead of reaching review and failing at ``finish``."""
    from coquill_engine.render.checks import completeness, evaluate_rules

    res = _resolve(job, compiled)
    for g in completeness(job, compiled, draft=False):
        if g.reason in ("ack", "rule", "min_items"):
            return False
        path = g.field
        root = path.split("[", 1)[0]
        if res.reach.get(root) == "unknown":
            continue
        if "[" in path and res.item_reach.get(path) == "unknown":
            continue
        return False
    return not any(
        f.code == "RUL001" and f.severity is Severity.ERROR
        for f in evaluate_rules(job, compiled, _resolved=res)
    )


def _default_display(spec: FieldSpec, today: Any) -> str | None:
    from coquill_engine.job.apply import display_value
    from coquill_engine.values.parse import resolve_default

    if spec.default is None:
        return None
    try:
        value = resolve_default(spec, today=today)
    except ValueError:
        return None
    return None if value is None else display_value(spec, value)


def _mark(spec: FieldSpec, entry: ValueEntry | None) -> str:
    if entry is None:
        if spec.default is not None:
            return "filled"
        return "missing" if spec.required else "optional"
    return {
        ValueState.SET: "filled",
        ValueState.NEEDS_CONFIRM: "confirm",
        ValueState.PENDING: "pending",
        ValueState.SKIPPED: "skipped",
    }[entry.state]


def _list_mark(job: JobFile, spec: FieldSpec, res: Any) -> tuple[str, int]:
    name = spec.name
    rows = job.lists.get(name) or []
    entry = job.scalars.get(name)
    if not rows:
        if entry is not None and entry.state in (
            ValueState.PENDING,
            ValueState.SKIPPED,
        ):
            return _mark(spec, entry), 0
        return ("missing" if spec.required else "optional"), 0
    marks = set()
    for i, item in enumerate(rows, start=1):
        for attr, ispec in spec.item_fields.items():
            if res.item_reach.get(f"{name}[{i}].{attr}", "true") != "true":
                continue
            marks.add(_mark(ispec, item.fields.get(attr)))
    if spec.min_items and len(rows) < spec.min_items:
        marks.add("missing")
    for m in ("confirm", "pending", "missing"):
        if m in marks:
            return m, len(rows)
    return "filled", len(rows)


def _short(spec: FieldSpec) -> str:
    from coquill_engine.values.types import SHORT

    return SHORT.get(spec.type, "")


def _header(text: str) -> str:
    return text if len(text) <= HEADER_MAX else text[: HEADER_MAX - 1] + "…"


def _card_for(spec: FieldSpec, path: str) -> Card | None:
    label = spec.label or spec.name
    from coquill_engine.protocol.budget import CARD_MAX_OPTIONS

    if spec.type is FieldType.CHOICE and 2 <= len(spec.choices) <= CARD_MAX_OPTIONS:
        # a host question card takes 2 to 4 options; a bigger choice is an
        # ``ask:`` with its keys (the formatter points at ``explain``)
        return Card(
            kind="choice",
            question=spec.ask or f"{label}?",
            header=_header(label),
            options=[CardOption(c.label or c.key, c.key, c.help) for c in spec.choices],
            field=path,
        )
    if spec.type is FieldType.BOOLEAN:
        return Card(
            kind="yesno",
            question=spec.ask or f"{label}?",
            header=_header(label),
            options=[CardOption("Yes", "yes"), CardOption("No", "no")],
            field=path,
        )
    return None


def _ask(spec: FieldSpec, path: str, today: Any) -> Ask:
    return Ask(
        field=path,
        question=spec.ask or f"{spec.label or spec.name}?",
        type=spec.type.value,
        optional=not spec.required,
        default=_default_display(spec, today),
        help=spec.help,
        choices=[c.key for c in spec.choices] if spec.type is FieldType.CHOICE else [],
    )


def _latest_turn(job: JobFile) -> int | None:
    undone = {r.n for r in job.turns.values() if r.undone}
    for ev in reversed(job.events):
        if ev.kind == "turn" and ev.turn is not None and ev.turn not in undone:
            return ev.turn
    return None


# --------------------------------------------------------------------- view


def view(
    job: JobFile, compiled: CompiledTemplate, *, today: str, max_asks: int = 3
) -> InterviewView:
    """Compute everything a response shows. ``status`` becomes REVIEW when no
    reachable required value is missing/pending/unconfirmed and no rule error
    or unacked escalation remains; then ``review`` holds page 1 of the table.
    Next asks follow ``compiled.order`` from the first missing field's group;
    cards for choice/boolean asks, ``add_another`` for lists at/above min,
    ``confirm`` at review.

    DONE and CANCELLED jobs keep their status. At review, when an earlier
    turn's recorded response (not the latest turn's) already showed the
    table (state ``review``), the table holds only the rows the latest turn changed
    (``changed_only``), unless it changed none."""
    import datetime as dt

    today_d = dt.date.fromisoformat(today)
    res = _resolve(job, compiled)
    if job.status in (JobStatus.DONE, JobStatus.CANCELLED):
        status = job.status
    else:
        status = (
            JobStatus.REVIEW if review_ready(job, compiled) else JobStatus.COLLECTING
        )

    entries: list[IndexEntry] = []
    hidden: list[HiddenField] = []
    pending = confirm = filled = total = 0
    missing_first: str | None = None
    candidates: list[tuple[str, FieldSpec, str]] = []  # (field, spec, path)
    for name in _ordered(compiled):
        spec = compiled.fields[name]
        t = res.reach.get(name, "true")
        if t == "unknown":
            hidden.append(HiddenField(name, spec.when.src if spec.when else ""))
            continue
        if t != "true":
            continue
        if spec.type is FieldType.LIST:
            mark, count = _list_mark(job, spec, res)
            entries.append(
                IndexEntry(
                    name,
                    _short(spec),
                    spec.required,
                    mark,
                    count,
                    item_fields=[
                        a + ("*" if ispec.required else "")
                        for a, ispec in spec.item_fields.items()
                    ],
                )
            )
            rows = job.lists.get(name) or []
            if not rows and mark in ("missing", "optional"):
                candidates.append((name, spec, name))
            for i, item in enumerate(rows, start=1):
                for attr, ispec in spec.item_fields.items():
                    path = f"{name}[{i}].{attr}"
                    it = res.item_reach.get(path, "true")
                    if it == "unknown":
                        hidden.append(
                            HiddenField(path, ispec.when.src if ispec.when else "")
                        )
                        continue
                    if it != "true":
                        continue
                    e = item.fields.get(attr)
                    if e is None and ispec.default is None:
                        candidates.append((name, ispec, path))
                        if ispec.required and missing_first is None:
                            missing_first = name
                    elif e is not None:
                        pending += e.state is ValueState.PENDING
                        confirm += e.state is ValueState.NEEDS_CONFIRM
        else:
            e = job.scalars.get(name)
            mark = _mark(spec, e)
            entries.append(IndexEntry(name, _short(spec), spec.required, mark))
            if e is None:
                candidates.append((name, spec, name))
            else:
                pending += e.state is ValueState.PENDING
                confirm += e.state is ValueState.NEEDS_CONFIRM
        if mark == "missing" and missing_first is None:
            missing_first = name
        if spec.required:
            total += 1
            filled += mark in ("filled", "skipped")
        elif mark in ("pending", "confirm"):
            pass
    index = FieldIndex(entries)
    progress = Progress(filled, total, pending, confirm)
    rules = _rule_findings(job, compiled, res)

    asks: list[Ask] = []
    cards: list[Card] = []
    review: ReviewTable | None = None
    if status is JobStatus.REVIEW:
        review = _auto_review(job, compiled, res, today_d)
        cards.append(
            Card(
                kind="confirm",
                question="Ready to create the document?",
                header="Confirm",
                options=[
                    CardOption("Create it", "finish"),
                    CardOption("Change something", "change"),
                ],
            )
        )
    elif status is JobStatus.COLLECTING:
        asks, cards = _asks(
            job, compiled, res, candidates, missing_first, max_asks, today_d
        )
    return InterviewView(
        status=status,
        index=index,
        hidden=hidden,
        asks=asks,
        cards=cards,
        progress=progress,
        review=review,
        rules=rules,
    )


def _group_of(compiled: CompiledTemplate, name: str) -> str | None:
    spec = compiled.fields.get(name)
    if spec is not None and spec.group:
        return spec.group
    for g in compiled.groups:
        if name in g.fields:
            return g.id
    return None


def _asks(
    job: JobFile,
    compiled: CompiledTemplate,
    res: Any,
    candidates: list[tuple[str, FieldSpec, str]],
    missing_first: str | None,
    max_asks: int,
    today: Any,
) -> tuple[list[Ask], list[Card]]:
    order = _ordered(compiled)
    rank = {n: i for i, n in enumerate(order)}
    if not candidates:
        picked: list[tuple[str, FieldSpec, str]] = []
    else:
        start_name = missing_first or candidates[0][0]
        group = _group_of(compiled, start_name)
        start = rank.get(start_name, 0)
        if group is not None:
            members = [n for n in order if _group_of(compiled, n) == group]
            start = min(rank[n] for n in members) if members else start

        def key(c: tuple[str, FieldSpec, str]) -> tuple:
            r = rank.get(c[0], len(order))
            in_group = group is not None and _group_of(compiled, c[0]) == group
            # same group first, then the rest of the order from the start, wrapping
            return (0 if in_group else 1, (r - start) % max(len(order), 1), c[2])

        # required-and-missing before optional / defaulted within that order
        ordered = sorted(candidates, key=key)
        req = [c for c in ordered if c[1].required and c[1].default is None]
        rest = [c for c in ordered if c not in req]
        picked = (req + rest)[:max_asks]
    asks: list[Ask] = []
    cards: list[Card] = []
    for _name, spec, path in picked:
        if spec.type is FieldType.LIST:
            first = next(iter(spec.item_fields.values()), None)
            a = _ask(spec, path, today)
            a.type = "list"
            if first is not None:  # the item fields are named in the index
                a.help = (a.help + " " if a.help else "") + (
                    f"add items with {path}[+].{first.name} then {path}[-1].<field>"
                )
            asks.append(a)
            continue
        asks.append(_ask(spec, path, today))
        card = _card_for(spec, path)
        if card is not None:
            cards.append(card)
    cards.extend(_add_another(job, compiled, res))
    return asks, cards


def _add_another(job: JobFile, compiled: CompiledTemplate, res: Any) -> list[Card]:
    """``add_another`` for a list the latest turn added to, when its items are
    complete and it is at or above its minimum and below its maximum."""
    turn = _latest_turn(job)
    if turn is None:
        return []
    touched = {
        ev.data.get("list")
        for ev in job.events
        if ev.turn == turn and ev.kind == "item_added"
    }
    out = []
    for name in _ordered(compiled):
        spec = compiled.fields[name]
        if name not in touched or res.reach.get(name) != "true":
            continue
        mark, count = _list_mark(job, spec, res)
        if mark != "filled" or (spec.max_items and count >= spec.max_items):
            continue
        label = spec.label or name
        out.append(
            Card(
                kind="add_another",
                question=f"Add another {label.lower()} item?",
                header=_header(label),
                options=[
                    CardOption("Add another", "yes"),
                    CardOption("That's all", "no"),
                ],
                field=name,
            )
        )
    return out


# ------------------------------------------------------------- review table


def source_text(entry: ValueEntry | None, *, has_default: bool = True) -> str:
    """The table's Source column (DESIGN.md §9.3), without the flag. Empty for
    something nobody supplied (no entry and no author default)."""
    if entry is None:
        return "default" if has_default else ""
    src = entry.source
    kind = src.kind
    if kind is SourceKind.USER:
        return "you"
    if kind is SourceKind.FILE:
        return f"from {src.ref}"
    if kind is SourceKind.DEFAULT:
        return "default"
    if kind is SourceKind.SUGGESTED:
        return "suggested by Claude"
    if kind is SourceKind.JOB:
        return f"from job {src.ref}"
    if kind is SourceKind.TOOL:
        return f"supplied by another tool ({src.ref})"
    if kind is SourceKind.ANSWERS:
        return "answers file"
    return kind.value


def _flag(entry: ValueEntry | None) -> str:
    if entry is None:
        return ""
    return {
        ValueState.NEEDS_CONFIRM: "confirm",
        ValueState.PENDING: "pending",
        ValueState.SKIPPED: "skipped",
    }.get(entry.state, "")


def _value_text(spec: FieldSpec, entry: ValueEntry | None, today: Any) -> str:
    from coquill_engine.job.apply import display_entry

    if entry is None:
        d = _default_display(spec, today)
        return (
            d if d is not None else ("(not answered)" if spec.required else "not given")
        )
    return display_entry(spec, entry) or ""


def _rows(
    job: JobFile,
    compiled: CompiledTemplate,
    res: Any,
    today: Any,
    only_turn: int | None,
) -> list[ReviewRow]:
    rows: list[ReviewRow] = []
    for name in _ordered(compiled):
        spec = compiled.fields[name]
        if res.reach.get(name) != "true":
            continue
        label = spec.label or name
        if spec.type is not FieldType.LIST:
            e = job.scalars.get(name)
            if only_turn is not None and (e is None or e.turn != only_turn):
                continue
            flag = _flag(e)
            if only_turn is not None and not flag:
                flag = "changed"
            rows.append(
                ReviewRow(
                    name,
                    label,
                    _value_text(spec, e, today),
                    source_text(e, has_default=spec.default is not None),
                    flag,
                )
            )
            continue
        items = job.lists.get(name) or []
        if not items:
            e = job.scalars.get(name)
            if only_turn is not None and (e is None or e.turn != only_turn):
                continue
            value = (
                "not given"
                if e is not None and e.state is ValueState.SKIPPED
                else (
                    "pending"
                    if e is not None and e.state is ValueState.PENDING
                    else "(none)"
                )
            )
            rows.append(
                ReviewRow(name, label, value, source_text(e) if e else "", _flag(e))
            )
            continue
        for i, item in enumerate(items, start=1):
            parts: list[str] = []
            sources: list[str] = []
            flags: list[str] = []
            touched = False
            for attr, ispec in spec.item_fields.items():
                path = f"{name}[{i}].{attr}"
                if res.item_reach.get(path, "true") != "true":
                    continue
                e = item.fields.get(attr)
                touched |= e is not None and e.turn == only_turn
                parts.append(f"{ispec.label or attr}: {_value_text(ispec, e, today)}")
                s = source_text(e, has_default=ispec.default is not None)
                if s and s not in sources:
                    sources.append(s)
                f = _flag(e)
                if f and f not in flags:
                    flags.append(f)
            if only_turn is not None and not touched:
                continue
            flag = next((f for f in ("confirm", "pending") if f in flags), "")
            if only_turn is not None and not flag:
                flag = "changed"
            rows.append(
                ReviewRow(
                    f"{name}[{i}]",
                    f"{label} {i}",
                    "; ".join(parts),
                    ", ".join(sources),
                    flag,
                )
            )
    return rows


def _paged(rows: list[ReviewRow], page: int, changed_only: bool) -> ReviewTable:
    from coquill_engine.protocol.budget import paginate_rows

    pages = paginate_rows(rows)
    page = min(max(page, 1), len(pages))
    return ReviewTable(
        rows=pages[page - 1], page=page, pages=len(pages), changed_only=changed_only
    )


def _auto_review(
    job: JobFile, compiled: CompiledTemplate, res: Any, today: Any
) -> ReviewTable:
    turn = _latest_turn(job)
    shown_before = any(
        not r.undone and r.n != turn and (r.response or {}).get("state") == "review"
        for r in job.turns.values()
    )
    if shown_before:
        if turn is not None:
            changed = _rows(job, compiled, res, today, turn)
            if changed:
                return _paged(changed, 1, True)
    return _paged(_rows(job, compiled, res, today, None), 1, False)


def review_table(
    job: JobFile,
    compiled: CompiledTemplate,
    *,
    page: int = 1,
    changed_only: bool = False,
) -> ReviewTable:
    """Rows in ``compiled.order``; list items as ``Label 1``, ``Label 2``;
    paging by ``protocol.budget`` (DESIGN.md §10.5).

    Every reachable value with its source; values not yet stored show the
    author's default (source ``default``) or ``(not answered)``. Closed and
    hidden fields are left out (closed values are kept in the job and
    excluded from the document). ``changed_only``: rows the latest turn
    changed, flagged ``changed`` (or their confirm/pending flag)."""
    from coquill_engine.render.context import today_for

    res = _resolve(job, compiled)
    today = today_for(compiled)
    turn = _latest_turn(job) if changed_only else None
    if changed_only and turn is None:
        changed_only = False
    return _paged(_rows(job, compiled, res, today, turn), page, changed_only)
