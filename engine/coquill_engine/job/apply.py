"""Apply a parsed body to a job (ENG-19, GEN-2, GEN-4, GEN-15). Owner: WP-F.

Each line is applied on its own, in order; a rejected line changes nothing.
The whole call is one turn: events for its lines share ``turn``; state is
saved once (by the command). Rules enforced here:
* unknown field -> rejected with up to 3 nearest names (difflib), never created;
* a field not currently reachable -> rejected ("hidden until <gate>"), except
  that a body may set the gate and its dependants in one call (lines are
  applied in order, so put the gate first; a dependant before its gate is
  retried once after all other lines);
* gate or choice set with ``!from user`` requires a ``!quote`` for that path,
  else rejected ("gate needs the user's words"); ``!from suggested`` on a gate
  or choice is rejected unless the field has an author default (GEN-15);
* suggested/tool/job sources -> NEEDS_CONFIRM; ``!confirm`` or a re-send
  ``!from user`` promotes to SET;
* ``!skip`` only on optional fields; ``!pending`` on any field.

Further choices this module makes (WP-F; see the package report):
* a field is a *gate* when its ``gates`` list is non-empty or the template
  tests it (``render.checks.tested_names``), so a boolean that switches a
  clause of literal text needs a quote too; every choice needs one;
* ``!confirm`` of a gate or choice also needs a ``!quote`` (the user's yes, in
  their words); ``!from default`` is accepted only for the author's own
  default value; a ``[-1]`` after a refused ``[+]`` is refused, never written
  into the previous item;
* events: every value event carries ``path`` and the full ``entry``; item
  events also ``list``, ``uid`` and ``attr``, so :func:`rebuild` can replay
  the log after items were removed;
* when the job reaches review, defaults and auto-skips are written inside the
  same turn (so ``undo`` of that turn removes them) and ``job.status`` is set
  to REVIEW (or back to COLLECTING) here; DONE and CANCELLED are never
  touched.
"""

from __future__ import annotations

import datetime as dt
import difflib
import hashlib
from dataclasses import dataclass, field
from typing import Any

from coquill_engine.errors import StateConflict
from coquill_engine.schema.common import FieldType
from coquill_engine.schema.compiled import CompiledTemplate, FieldSpec
from coquill_engine.schema.job import (
    JobFile,
    JobStatus,
    ListItem,
    RuleAck,
    SourceKind,
    ValueEntry,
    ValueSource,
    ValueState,
)
from coquill_engine.schema.response import Change, GateChange, LineResult
from coquill_engine.schema.setinput import APPEND, LAST, SetBody, SetLine

VALUE_EVENTS = ("value_set", "value_changed", "value_confirmed", "pending", "skipped")
_CREATING = ("assign", "pending", "skip")  # kinds whose [+] makes an item
_NEEDS_CONFIRM_SOURCES = (SourceKind.SUGGESTED, SourceKind.TOOL, SourceKind.JOB)


@dataclass
class ApplyOutcome:
    lines: list[LineResult] = field(default_factory=list)
    changes: list[Change] = field(default_factory=list)
    gates: list[GateChange] = field(default_factory=list)
    first_seq: int = 0
    last_seq: int = 0

    @property
    def rejected(self) -> int:
        return sum(1 for r in self.lines if r.status == "rejected")


# ------------------------------------------------------------------ helpers


def _resolve(job: JobFile, compiled: CompiledTemplate) -> Any:
    """The one gate-mode pass (reach, item reach, answered) from WP-C3."""
    from coquill_engine.render.context import resolve

    return resolve(job, compiled, mode="gate")


def _next_seq(job: JobFile) -> int:
    return (job.events[-1].seq if job.events else 0) + 1


def _last_seq(job: JobFile) -> int:
    return job.events[-1].seq if job.events else 0


def display_value(spec: FieldSpec, value: Any) -> str:
    """A canonical value as the document prints it (raw, untruncated)."""
    from coquill_engine.values.display import wrap

    kw: dict[str, Any] = dict(
        label=spec.label or spec.name, display_mode=spec.display, choices=spec.choices
    )
    try:
        return str(wrap(spec.type.value, value, fmt=spec.format, **kw))
    except (ValueError, TypeError, KeyError, ArithmeticError):
        try:
            return str(wrap(spec.type.value, value, fmt=None, **kw))
        except (ValueError, TypeError, KeyError, ArithmeticError):
            return str(value)


def display_entry(spec: FieldSpec | None, entry: ValueEntry | None) -> str | None:
    """What a value shows as in ``changed:`` lines and the table."""
    if entry is None:
        return None
    if entry.state is ValueState.PENDING:
        return "pending" + (f" ({entry.reason})" if entry.reason else "")
    if entry.state is ValueState.SKIPPED:
        return "not given"
    if spec is None or entry.value is None:
        return entry.entered
    return display_value(spec, entry.value)


def is_gate(compiled: CompiledTemplate, name: str, attr: str | None = None) -> bool:
    """Does this answer open or close clauses? (GEN-15)."""
    from coquill_engine.render.checks import tested_names

    spec = compiled.fields.get(name)
    if spec is None:
        return False
    tested = _tested_cache(compiled, tested_names)
    if attr is None:
        return bool(spec.gates) or name in tested
    ispec = spec.item_fields.get(attr)
    if ispec is None:
        return False
    return bool(ispec.gates) or f"{name}.{attr}" in tested


_TESTED: dict[int, tuple[CompiledTemplate, set[str]]] = {}


def _tested_cache(compiled: CompiledTemplate, fn: Any) -> set[str]:
    hit = _TESTED.get(id(compiled))
    if hit is None or hit[0] is not compiled:
        hit = (compiled, fn(compiled))
        _TESTED[id(compiled)] = hit
    return hit[1]


def _needs_quote(
    compiled: CompiledTemplate, spec: FieldSpec, name: str, attr: str | None
) -> bool:
    return spec.type is FieldType.CHOICE or is_gate(compiled, name, attr)


def clean_text(text: str | None) -> str | None:
    """Free text from a body (pending reasons, quotes, acknowledgement words,
    source names, rejected-line echoes) normalised as a single-line text
    value: no CR, ESC, BEL or other control survives into the job file, the
    response or the record."""
    if text is None:
        return None
    from coquill_engine.errors import EncodingRefused
    from coquill_engine.values.normalise import normalise

    try:
        return normalise(text, FieldType.TEXT).text
    except EncodingRefused:
        return " ".join("".join(ch if ch.isprintable() else " " for ch in text).split())


def clean_entered(text: str) -> str:
    """``entered`` as received, minus control characters: line feeds and tabs
    are kept (block values), every other control becomes a space."""
    return "".join(ch if ch in "\n\t" or ch.isprintable() else " " for ch in text)


def _src(line: SetLine) -> ValueSource:
    return ValueSource(line.source.kind, clean_text(line.source.ref) or None)


def _suggest(word: str, candidates: list[str]) -> list[str]:
    return difflib.get_close_matches(word, candidates, n=3, cutoff=0.6)


def _item_uid(job: JobFile, turn: int | None, lineno: int, salt: str = "") -> str:
    taken = {it.uid for rows in job.lists.values() for it in rows} | {
        ev.data.get("uid") for ev in job.events if ev.kind == "item_added"
    }
    seed = f"{job.job_uid}|{turn if turn is not None else 'none'}|{lineno}{salt}"
    k = 0
    while True:
        uid = hashlib.sha256(
            f"{seed}|{k}".encode() if k else seed.encode()
        ).hexdigest()[:8]
        if uid not in taken:
            return uid
        k += 1


def _source_words(src: ValueSource) -> str:
    kind = src.kind
    if kind is SourceKind.SUGGESTED:
        return "suggested by Claude: the user must say yes"
    if kind is SourceKind.TOOL:
        return f"supplied by another tool ({src.ref}): confirm with the user"
    if kind is SourceKind.JOB:
        return f"copied from job {src.ref}: confirm with the user"
    return "needs confirming"


# --------------------------------------------------------------- snapshots

_Key = tuple  # ("", name) for scalars; (list, uid, attr) for item fields


def _snapshot(job: JobFile) -> dict[_Key, tuple[str, ValueEntry]]:
    out: dict[_Key, tuple[str, ValueEntry]] = {}
    for name, entry in job.scalars.items():
        out[("", name)] = (name, entry)
    for name, rows in job.lists.items():
        for i, item in enumerate(rows, start=1):
            for attr, entry in item.fields.items():
                out[(name, item.uid, attr)] = (f"{name}[{i}].{attr}", entry)
    return out


def _reach_map(job: JobFile, res: Any) -> dict[_Key, tuple[str, str]]:
    """key -> (path text, truth value) for every top-level field and item field."""
    out: dict[_Key, tuple[str, str]] = {}
    for name, t in res.reach.items():
        out[("", name)] = (name, t)
    for name, rows in job.lists.items():
        for i, item in enumerate(rows, start=1):
            prefix = f"{name}[{i}]."
            for path, t in res.item_reach.items():
                if path.startswith(prefix):
                    attr = path[len(prefix) :]
                    out[(name, item.uid, attr)] = (path, t)
    return out


def _spec_for(compiled: CompiledTemplate, key: _Key) -> FieldSpec | None:
    if key[0] == "":
        return compiled.fields.get(key[1])
    lspec = compiled.fields.get(key[0])
    return lspec.item_fields.get(key[2]) if lspec else None


class _GateTracker:
    """Net reachability transitions over a call, with the cause of the last."""

    def __init__(self, job: JobFile, compiled: CompiledTemplate, res: Any) -> None:
        self.job = job
        self.compiled = compiled
        self.first = _reach_map(job, res)
        self.last = dict(self.first)
        self.cause: dict[_Key, str] = {}

    def update(self, res: Any, cause: str) -> None:
        now = _reach_map(self.job, res)
        for key, (path, t) in now.items():
            if key not in self.first:
                continue  # an item added in this call: nothing opened or closed
            if self.last.get(key, (path, t))[1] != t:
                self.cause[key] = cause
            self.last[key] = (path, t)

    def changes(self) -> list[GateChange]:
        groups: dict[tuple[str, str], list[str]] = {}
        order: list[tuple[str, str]] = []
        live = _reach_map(self.job, _resolve(self.job, self.compiled))
        for key in self._ordered(self.first):
            if key not in live:
                continue  # item removed in this call
            before = self.first[key][1]
            path, after = self.last[key]
            if before == after:
                continue
            if after == "true":
                kind = "opened"
            elif after == "false":
                kind = "closed"
            elif before == "true":
                kind = "invalidated"
            else:
                continue  # closed -> hidden: nothing to do either way
            spec = _spec_for(self.compiled, key)
            label = live[key][0]
            if kind == "opened" and spec is not None and spec.required:
                label += "*"
            g = (kind, self.cause.get(key, "an earlier answer changed"))
            if g not in groups:
                groups[g] = []
                order.append(g)
            groups[g].append(label)
        return [GateChange(kind, groups[(kind, why)], why) for kind, why in order]

    def _ordered(self, keys: dict[_Key, Any]) -> list[_Key]:
        rank = {n: i for i, n in enumerate(self.compiled.order)}
        big = len(rank) + len(self.compiled.fields)

        def k(key: _Key) -> tuple:
            name = key[1] if key[0] == "" else key[0]
            return (rank.get(name, big), name, key[0] != "", str(key))

        return sorted(keys, key=k)


# ----------------------------------------------------------------- applier


class _Rejected(Exception):
    def __init__(self, reason: str, suggestions: list[str] | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.suggestions = suggestions or []


class _Defer(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass
class _Target:
    spec: FieldSpec  # the field's spec (item spec for item fields)
    name: str  # top-level field
    attr: str | None = None
    uid: str | None = None  # item uid (None: scalar, list-level, or not yet made)
    append_line: int | None = None  # [+] of this line still to be made
    list_level: bool = False


class _Applier:
    def __init__(
        self,
        job: JobFile,
        compiled: CompiledTemplate,
        *,
        turn: int | None,
        now: str,
        today: dt.date,
    ) -> None:
        self.job = job
        self.compiled = compiled
        self.turn = turn
        self.now = now
        self.today = today
        self.out = ApplyOutcome()
        self.quotes: dict[int, str] = {}  # value line -> the user's words
        self.orphan_quotes: list[SetLine] = []
        self.created: dict[int, tuple[str, str]] = {}  # [+] line -> (list, uid)
        self.append_line: dict[str, int] = {}  # list -> latest [+] line
        self.last_ref: dict[int, tuple[str, Any]] = {}  # [-1] line -> its item
        self.failed_append: set[int] = set()
        self.deferred_append: set[int] = set()
        self.changes: dict[str, Change] = {}
        # key -> {"old": entry before this body, "lines": [lineno], "spec"}
        self.touched: dict[tuple, dict[str, Any]] = {}
        self._res: Any = None
        self.tracker: _GateTracker | None = None

    # -- state access
    @property
    def res(self) -> Any:
        if self._res is None:
            self._res = _resolve(self.job, self.compiled)
        return self._res

    def changed(self, cause: str) -> None:
        self._res = None
        if self.tracker is not None:
            self.tracker.update(self.res, cause)

    def event(self, kind: str, **data: Any) -> Any:
        from coquill_engine.job import events

        return events.append(self.job, kind, at=self.now, turn=self.turn, **data)

    def items(self, name: str) -> list[ListItem]:
        return self.job.lists.get(name, [])

    def item_index(self, name: str, uid: str) -> int:
        for i, it in enumerate(self.items(name), start=1):
            if it.uid == uid:
                return i
        raise KeyError(uid)

    def item(self, name: str, uid: str) -> ListItem:
        return self.items(name)[self.item_index(name, uid) - 1]

    def path_text(self, t: _Target) -> str:
        if t.attr is None and t.uid is None:
            return t.name
        if t.uid is None:
            return f"{t.name}[+].{t.attr}"
        i = self.item_index(t.name, t.uid)
        return f"{t.name}[{i}]" + (f".{t.attr}" if t.attr else "")

    def get_entry(self, t: _Target) -> ValueEntry | None:
        if t.uid is None:
            return None if t.attr is not None else self.job.scalars.get(t.name)
        return self.item(t.name, t.uid).fields.get(t.attr or "")

    # -- results
    def result(self, line: SetLine, path: str, status: str, **kw: Any) -> None:
        self.out.lines.append(LineResult(line.lineno, path, status, **kw))

    def reject(self, line: SetLine, path: str, reason: str, sugg: list[str]) -> None:
        path = clean_text(path) or ""
        reason = clean_text(reason) or ""
        self.result(line, path, "rejected", reason=reason, suggestions=sugg)
        self.event(
            "line_rejected",
            line=line.lineno,
            path=path,
            reason=reason,
            raw=clean_text(line.raw[:500]),
        )

    # -- targets
    def target(self, line: SetLine, *, creating: bool = False) -> _Target:
        path = line.path
        assert path is not None
        name = path.field
        spec = self.compiled.fields.get(name)
        if spec is None:
            if name in self.compiled.computed:
                raise _Rejected("worked out from other answers; it is never asked")
            cands = list(self.compiled.fields)
            sugg = _suggest(name, cands)
            for lname, lspec in self.compiled.fields.items():
                if name in lspec.item_fields:
                    sugg.append(f"{lname}[+].{name}")
            raise _Rejected("unknown field", sugg[:3])
        if path.index is None:
            if spec.type is FieldType.LIST:
                if line.kind == "assign":
                    first = next(iter(spec.item_fields), "field")
                    raise _Rejected(
                        f"a list is filled item by item: {name}[+].{first}",
                        [f"{name}[+].{a}" for a in list(spec.item_fields)[:3]],
                    )
                if line.kind == "confirm":
                    raise _Rejected(f"confirm item values: {name}[n].<field>")
                return _Target(spec, name, list_level=True)
            return _Target(spec, name)
        if spec.type is not FieldType.LIST:
            raise _Rejected(f"{name} is not a list", [name])
        ispec = None
        if path.attr is not None:
            ispec = spec.item_fields.get(path.attr)
            if ispec is None:
                raise _Rejected(
                    f"{name} items have no field {path.attr}",
                    [
                        f"{name}[{path.text().split('[')[1].split(']')[0]}].{a}"
                        for a in _suggest(path.attr, list(spec.item_fields))
                    ]
                    or [f"{name}[n].{a}" for a in list(spec.item_fields)[:3]],
                )
        items = self.items(name)
        t = _Target(ispec or spec, name, path.attr)
        if path.index == APPEND:
            if line.lineno in self.created:  # made on an earlier pass
                t.uid = self.created[line.lineno][1]
                return t
            if spec.max_items is not None and len(items) >= spec.max_items:
                raise _Rejected(f"{name} takes at most {spec.max_items} items")
            t.append_line = line.lineno
            return t
        if path.index == LAST:
            # [-1] belongs to the item that was last when the line was first
            # read, on every retry and in the end-of-body take-back (§23)
            bound = self.last_ref.get(line.lineno)
            if bound is None:
                ref = self.append_line.get(name)
                if ref is not None:
                    bound = ("append", ref)
                elif items:
                    bound = ("uid", items[-1].uid)
                else:
                    raise _Rejected(
                        f"{name} has no items yet; add one with {name}[+].<field>"
                    )
                self.last_ref[line.lineno] = bound
            kind, ref = bound
            if kind == "uid":
                if not any(it.uid == ref for it in items):
                    raise _Rejected(
                        f"the item [-1] meant on line {line.lineno} is gone"
                    )
                t.uid = ref  # type: ignore[assignment]
                return t
            if ref in self.failed_append:
                raise _Rejected(
                    f"the item added on line {ref} was refused, so [-1] has "
                    "nothing new to fill"
                )
            if ref not in self.created:
                raise _Defer(f"waits for the item added on line {ref}")
            t.uid = self.created[ref][1]  # type: ignore[index]
            return t
        assert path.index is not None
        if path.index > len(items):
            raise _Rejected(
                f"{name} has {len(items)} item(s); use {name}[+] to add one"
            )
        t.uid = items[path.index - 1].uid
        return t

    # -- reachability
    def reach(self, t: _Target) -> tuple[str, str | None]:
        """(truth, gate src) of the target; for a [+] not yet made, of the list
        (its item-level condition is checked once the item exists)."""
        lspec = self.compiled.fields[t.name]
        top = self.res.reach.get(t.name, "true")
        if top != "true" or t.attr is None or t.uid is None:
            return top, lspec.when.src if lspec.when else None
        path = f"{t.name}[{self.item_index(t.name, t.uid)}].{t.attr}"
        ispec = lspec.item_fields.get(t.attr)
        return self.res.item_reach.get(path, "true"), (
            ispec.when.src if ispec is not None and ispec.when else None
        )

    def require_reachable(self, t: _Target) -> None:
        truth, src = self.reach(t)
        if truth == "true":
            return
        if truth == "unknown":
            raise _Defer(f"hidden until this is answered: {src}")
        raise _Defer(f"not used in this document: {src} is false")

    # -- item creation
    def make_item(self, t: _Target, line: SetLine) -> None:
        if t.append_line is None:
            return
        uid = _item_uid(self.job, self.turn, line.lineno)
        lst = self.job.lists.setdefault(t.name, [])
        lst.append(ListItem(uid))
        self.event("item_added", list=t.name, uid=uid, line=line.lineno)
        old = self.job.scalars.pop(t.name, None)
        if old is not None:  # a list-level skip/pending no longer applies
            self.event("value_cleared", path=t.name, previous=old)
        self.created[line.lineno] = (t.name, uid)
        t.uid = uid
        t.append_line = None
        self.changed(f"{t.name} item added")

    # -- writing
    def write(
        self, t: _Target, entry: ValueEntry, kind: str | None, line: SetLine, cause: str
    ) -> bool:
        """Store ``entry``; returns False when nothing changed."""
        old = self.get_entry(t)
        key = ("", t.name) if t.uid is None else (t.name, t.uid, t.attr or "")
        rec = self.touched.setdefault(key, {"old": old, "lines": [], "spec": t.spec})
        rec["lines"].append(line.lineno)
        if (
            old is not None
            and old.state is entry.state
            and old.value == entry.value
            and old.source.kind is entry.source.kind
            and old.source.ref == entry.source.ref
            and old.reason == entry.reason
        ):
            return False
        if kind is None:
            kind = "value_set" if old is None else "value_changed"
        path = self.path_text(t)
        entry.turn = self.turn
        data: dict[str, Any] = {"path": path, "entry": entry, "line": line.lineno}
        if t.uid is not None:
            data.update(list=t.name, uid=t.uid, attr=t.attr)
        ev = self.event(kind, **data)
        entry.seq = ev.seq
        if t.uid is not None:
            self.item(t.name, t.uid).fields[t.attr or ""] = entry
        else:
            self.job.scalars[t.name] = entry
        if old is not None:
            # ``changed:`` lists values that differ; a confirmation changes
            # only the state and is reported by the line result instead
            before = display_entry(t.spec, old)
            after = display_entry(t.spec, entry)
            prev = self.changes.get(path)
            first = prev.before if prev else before
            if first != after:
                self.changes[path] = Change(path, first, after)
            else:
                self.changes.pop(path, None)
        self.changed(cause)
        return True

    def clear(self, t: _Target, line: SetLine) -> bool:
        old = self.get_entry(t)
        if old is None:
            return False
        path = self.path_text(t)
        data: dict[str, Any] = {"path": path, "previous": old, "line": line.lineno}
        if t.uid is not None:
            data.update(list=t.name, uid=t.uid, attr=t.attr)
            del self.item(t.name, t.uid).fields[t.attr or ""]
        else:
            del self.job.scalars[t.name]
        self.event("value_cleared", **data)
        prev = self.changes.get(path)
        self.changes[path] = Change(
            path, prev.before if prev else display_entry(t.spec, old), None
        )
        self.changed(f"{path} cleared")
        return True

    # -- line kinds
    def apply_line(self, line: SetLine, final: bool) -> None:
        """Apply one line; on _Defer re-queue unless ``final``."""
        shown = line.path.text() if line.path else line.raw.split(":")[0][:40]
        try:
            handler = getattr(self, "do_" + line.kind)
            handler(line)
        except _Rejected as rej:
            if (
                line.path is not None
                and line.path.index == APPEND
                and line.kind in _CREATING
            ):
                self.failed_append.add(line.lineno)
                self.deferred_append.discard(line.lineno)
            self.reject(line, shown, rej.reason, rej.suggestions)
        except _Defer as d:
            if final:
                if line.path is not None and line.path.index == APPEND:
                    self.failed_append.add(line.lineno)
                self.reject(line, shown, d.reason, [])
            else:
                if (
                    line.path is not None
                    and line.path.index == APPEND
                    and line.lineno not in self.created
                ):
                    self.deferred_append.add(line.lineno)
                raise

    def do_invalid(self, line: SetLine) -> None:
        raise _Rejected(line.value or "not understood")

    def do_quote(self, line: SetLine) -> None:  # collected beforehand
        return

    def do_ack(self, line: SetLine) -> None:
        from coquill_engine.schema.common import Severity

        assert line.path is not None
        rule_id = line.path.field
        rule = next((r for r in self.compiled.rules if r.id == rule_id), None)
        if rule is None:
            raise _Rejected(
                "unknown rule", _suggest(rule_id, [r.id for r in self.compiled.rules])
            )
        if rule.severity is not Severity.ESCALATE:
            raise _Rejected("only escalation rules take !ack; fix the values instead")
        words = clean_text(line.value) or ""
        if not words:
            raise _Rejected(
                "an acknowledgement needs the user's words: "
                f"!ack {rule_id}: <what the user said>"
            )
        against = rule_basis(self.job, self.compiled, rule)
        self.job.acks = [a for a in self.job.acks if a.rule_id != rule_id]
        self.job.acks.append(RuleAck(rule_id, self.now, self.turn, words))
        self.event(
            "rule_ack", rule_id=rule_id, quote=words, against=against, line=line.lineno
        )
        self.changed(f"{rule_id} acknowledged")
        self.result(line, f"!ack {rule_id}", "accepted", display="acknowledged")

    def quote_for(self, line: SetLine, t: _Target) -> str | None:
        return self.quotes.get(line.lineno)

    def bind_quotes(self, lines: list[SetLine]) -> None:
        """Each ``!quote`` belongs to exactly one value line with the same
        path text: the next one after it, else the nearest one before it
        that has no quote yet. ``[-1]`` in two items therefore never shares
        or swaps the user's words."""
        values = [
            ln
            for ln in lines
            if ln.kind in ("assign", "confirm") and ln.path is not None
        ]
        quotes = [ln for ln in lines if ln.kind == "quote" and ln.path is not None]
        later: list[SetLine] = []
        for q in quotes:
            key = q.path.text()  # type: ignore[union-attr]
            nxt = next(
                (
                    v
                    for v in values
                    if v.lineno > q.lineno
                    and v.lineno not in self.quotes
                    and v.path.text() == key  # type: ignore[union-attr]
                ),
                None,
            )
            if nxt is None:
                later.append(q)
            else:
                self.quotes[nxt.lineno] = clean_text(q.value) or ""
        for q in later:
            key = q.path.text()  # type: ignore[union-attr]
            prev = next(
                (
                    v
                    for v in reversed(values)
                    if v.lineno < q.lineno
                    and v.lineno not in self.quotes
                    and v.path.text() == key  # type: ignore[union-attr]
                ),
                None,
            )
            if prev is None:
                self.orphan_quotes.append(q)
            else:
                self.quotes[prev.lineno] = clean_text(q.value) or ""

    def do_assign(self, line: SetLine) -> None:
        from coquill_engine.values.parse import parse_value, resolve_default

        t = self.target(line)
        spec = t.spec
        src = _src(line)
        quote = self.quote_for(line, t)
        src.quote = quote
        needs_quote = _needs_quote(self.compiled, spec, t.name, t.attr)
        text = line.value or ""
        result = parse_value(spec, text, today=self.today)
        if result.status == "rejected":
            raise _Rejected(
                result.reason or "not a valid value", result.suggestions or []
            )
        kind = src.kind
        if kind is SourceKind.DEFAULT:
            if spec.default is None:
                raise _Rejected("this field has no author default; use !from user")
            if result.value != resolve_default(spec, today=self.today):
                raise _Rejected(
                    "that is not the author's default; send the user's answer "
                    "with !from user"
                )
        if needs_quote:
            what = "choice" if spec.type is FieldType.CHOICE else "answer"
            if kind is SourceKind.USER and not quote:
                raise _Rejected(
                    f"this {what} opens or closes clauses: include the user's "
                    f"words with !quote {line.path.text() if line.path else t.name}: ..."
                )
            if kind is SourceKind.SUGGESTED and spec.default is None:
                raise _Rejected(
                    f"a suggested value is not accepted for this {what}; ask the user"
                )
        self.require_or_create(t, line)
        if kind in _NEEDS_CONFIRM_SOURCES:
            state = ValueState.NEEDS_CONFIRM
            reason = _source_words(src)
            if result.reason:
                reason += "; " + result.reason
        elif result.status == "confirm":
            state, reason = ValueState.NEEDS_CONFIRM, result.reason
        else:
            state, reason = ValueState.SET, None
        entry = ValueEntry(result.value, clean_entered(text), src, state, reason)
        path = self.path_text(t)
        self.write(t, entry, None, line, f"{path} = {result.display}")
        status = "confirm" if state is ValueState.NEEDS_CONFIRM else "accepted"
        self.result(
            line,
            path,
            status,
            display=result.display,
            entered=clean_entered(text),
            reason=reason,
        )

    def require_or_create(self, t: _Target, line: SetLine) -> None:
        """Reachability for the target, making a [+] item first if needed."""
        truth, src = self.reach(t)
        if truth != "true":
            self.require_reachable(t)  # raises _Defer
        if t.append_line is not None:
            self.make_item(t, line)
            self.require_reachable(t)

    def do_pending(self, line: SetLine) -> None:
        t = self.target(line)
        if t.list_level and self.items(t.name):
            raise _Rejected(f"{t.name} has items; mark an item field pending instead")
        self.require_or_create(t, line)
        entry = ValueEntry(
            None,
            None,
            _src(line),
            ValueState.PENDING,
            clean_text(line.value) or None,
        )
        path = self.path_text(t)
        self.write(t, entry, "pending", line, f"{path} pending")
        self.result(line, path, "accepted", display="pending", entered=None)

    def do_skip(self, line: SetLine) -> None:
        t = self.target(line)
        if t.spec.required:
            raise _Rejected(
                "required: it cannot be left out; use !pending if the user does not know yet"
            )
        if t.list_level and self.items(t.name):
            raise _Rejected(f"{t.name} has items; remove them with !remove first")
        self.require_or_create(t, line)
        entry = ValueEntry(
            None,
            None,
            _src(line),
            ValueState.SKIPPED,
            "not given",
        )
        path = self.path_text(t)
        self.write(t, entry, "skipped", line, f"{path} not given")
        self.result(line, path, "accepted", display="not given", entered=None)

    def do_unset(self, line: SetLine) -> None:
        t = self.target(line)
        if t.append_line is not None:
            raise _Rejected("!unset takes an existing value, not [+]")
        if t.list_level and self.items(t.name):
            raise _Rejected(f"{t.name} has items; remove them with !remove {t.name}[n]")
        path = self.path_text(t)
        self.clear(t, line)
        self.result(line, path, "accepted", display="cleared", entered=None)

    def do_confirm(self, line: SetLine) -> None:
        t = self.target(line)
        if t.append_line is not None:
            raise _Rejected("!confirm takes an existing value, not [+]")
        old = self.get_entry(t)
        path = self.path_text(t)
        if old is None or old.state in (ValueState.PENDING, ValueState.SKIPPED):
            raise _Rejected("there is no value to confirm; set it instead")
        if old.state is ValueState.SET:
            self.result(
                line,
                path,
                "accepted",
                display=display_entry(t.spec, old),
                entered=old.entered,
            )
            return
        quote = self.quote_for(line, t)
        if _needs_quote(self.compiled, t.spec, t.name, t.attr) and not quote:
            raise _Rejected(
                f"this answer opens or closes clauses: confirm it with the user's "
                f"words, !quote {line.path.text() if line.path else path}: ..."
            )
        self.require_reachable(t)
        src = ValueSource(old.source.kind, old.source.ref, quote or old.source.quote)
        entry = ValueEntry(old.value, old.entered, src, ValueState.SET, None)
        disp = display_entry(t.spec, entry)
        self.write(t, entry, "value_confirmed", line, f"{path} confirmed")
        self.result(line, path, "accepted", display=disp, entered=old.entered)

    def do_remove(self, line: SetLine) -> None:
        t = self.target(line)
        if t.uid is None:
            raise _Rejected(
                "!remove takes an existing item, e.g. !remove milestones[2]"
            )
        path = self.path_text(t)
        rows = self.job.lists[t.name]
        idx = self.item_index(t.name, t.uid)
        removed = rows.pop(idx - 1)
        if not rows:
            del self.job.lists[t.name]
        self.event(
            "item_removed", list=t.name, uid=removed.uid, path=path, line=line.lineno
        )
        self.changes[path] = Change(path, f"{len(removed.fields)} value(s)", None)
        self.changed(f"{path} removed")
        self.result(line, path, "accepted", display="removed", entered=None)

    def recheck(self) -> None:
        """Line order must not matter (DESIGN §21): a value this body wrote
        whose field is not reachable at the end of the body (a later line
        closed or hid its branch) is taken back and its lines are rejected,
        with the reason as it stands at the end. Repeated until stable,
        since taking back a gate can close further fields."""
        done: set[tuple] = set()
        while True:
            for key, rec in self.touched.items():
                if key in done:
                    continue
                if key[0] == "":
                    t = _Target(rec["spec"], key[1])
                else:
                    if not any(it.uid == key[1] for it in self.items(key[0])):
                        done.add(key)
                        continue
                    t = _Target(rec["spec"], key[0], key[2] or None, key[1])
                truth, src = self.reach(t)
                if truth == "true":
                    continue
                done.add(key)
                if truth == "unknown":
                    reason = f"hidden until this is answered: {src}"
                else:
                    reason = f"not used in this document: {src} is false"
                self.take_back(t, rec, reason)
                break
            else:
                return

    def take_back(self, t: _Target, rec: dict[str, Any], reason: str) -> None:
        path = self.path_text(t)
        cur = self.get_entry(t)
        old = rec["old"]
        slot = self.job.scalars if t.uid is None else self.item(t.name, t.uid).fields
        key = t.name if t.uid is None else (t.attr or "")
        extra: dict[str, Any] = {}
        if t.uid is not None:
            extra = dict(list=t.name, uid=t.uid, attr=t.attr)
        if cur is not old:
            if old is None:
                slot.pop(key, None)
                self.event(
                    "value_cleared", path=path, previous=cur, taken_back=True, **extra
                )
            else:
                import copy as _copy

                back = _copy.deepcopy(old)
                back.turn = self.turn  # as rebuild reads it from the event
                ev = self.event(
                    "value_changed", path=path, entry=back, taken_back=True, **extra
                )
                back.seq = ev.seq
                slot[key] = back
        self.changes.pop(path, None)
        lines = set(rec["lines"])
        for r in self.out.lines:
            if r.lineno in lines and r.status != "rejected":
                r.status, r.reason, r.suggestions = "rejected", reason, []
                self.event("line_rejected", line=r.lineno, path=r.path, reason=reason)
        self.changed(f"{path} taken back")

    # -- the call
    def run(self, body: SetBody) -> None:
        self.bind_quotes(body.lines)
        deferred: list[SetLine] = []
        for line in body.lines:
            if (
                line.path is not None
                and line.path.index == APPEND
                and line.kind in _CREATING
            ):
                self.append_line[line.path.field] = line.lineno
            if line.kind == "ack":
                continue
            try:
                self.apply_line(line, final=False)
            except _Defer:
                deferred.append(line)
        # retry deferred lines until a whole pass applies nothing more
        while deferred:
            again: list[SetLine] = []
            for line in deferred:
                try:
                    self.apply_line(line, final=False)
                except _Defer:
                    again.append(line)
            if len(again) == len(deferred):
                break
            deferred = again
        # what is still waiting is judged against the body's final state
        for line in deferred:
            try:
                self.apply_line(line, final=True)
            except _Defer:  # pragma: no cover - final never re-raises
                pass
        self.recheck()
        for line in [ln for ln in body.lines if ln.kind == "ack"]:
            self.apply_line(line, final=True)
        for line in self.orphan_quotes:
            self.reject(
                line,
                line.path.text(),  # type: ignore[union-attr]
                "a !quote needs a value line for the same path in this body",
                [],
            )
        # [+] items that ended up with no value are taken back
        for lineno, (name, uid) in sorted(self.created.items()):
            rows = self.job.lists.get(name, [])
            item = next((it for it in rows if it.uid == uid), None)
            if item is not None and not item.fields:
                path = f"{name}[{rows.index(item) + 1}]"
                rows.remove(item)
                if not rows:
                    del self.job.lists[name]
                self.event("item_removed", list=name, uid=uid, path=path, line=lineno)
                self.changed(f"{path} removed")
        self.out.lines.sort(key=lambda r: r.lineno)


# ---------------------------------------------------------------- settling


def settle(
    job: JobFile,
    compiled: CompiledTemplate,
    *,
    now: str,
    turn: int | None,
    today: dt.date,
    tracker: _GateTracker | None = None,
) -> bool:
    """When the job is ready for review, write each reachable field's author
    default (source default) and mark each reachable optional field with no
    entry skipped ("not given"), as events of ``turn``; repeat while that opens
    new fields. Then set ``job.status`` (REVIEW or COLLECTING) unless the job
    is DONE or CANCELLED. Returns True when the job is at review."""
    from coquill_engine.job import events
    from coquill_engine.job.state import interview_ready, review_ready
    from coquill_engine.values.parse import resolve_default

    if job.status in (JobStatus.DONE, JobStatus.CANCELLED):
        return False
    ready = False
    for _ in range(len(compiled.fields) + 2):
        ready = review_ready(job, compiled)
        if not ready and not interview_ready(job, compiled):
            break
        res = _resolve(job, compiled)
        wrote = False

        def put(path: str, spec: FieldSpec, slot: dict, key: str, extra: dict) -> None:
            nonlocal wrote
            if key in slot:
                return
            if spec.default is not None:
                value = resolve_default(spec, today=today)
                entry = ValueEntry(
                    value, None, ValueSource(SourceKind.DEFAULT), ValueState.SET
                )
                kind, cause = "value_set", f"{path} = default"
            elif not spec.required:
                entry = ValueEntry(
                    None,
                    None,
                    ValueSource(SourceKind.DEFAULT),
                    ValueState.SKIPPED,
                    "not given",
                )
                kind, cause = "skipped", f"{path} not given"
            else:
                return
            entry.turn = turn
            ev = events.append(
                job, kind, at=now, turn=turn, path=path, entry=entry, auto=True, **extra
            )
            entry.seq = ev.seq
            slot[key] = entry
            wrote = True
            if tracker is not None:
                tracker.update(_resolve(job, compiled), cause)

        for name in compiled.order + [
            n for n in compiled.fields if n not in compiled.order
        ]:
            spec = compiled.fields.get(name)
            if spec is None or res.reach.get(name) != "true":
                continue
            if spec.type is FieldType.LIST:
                rows = job.lists.get(name)
                if not rows:
                    if not spec.required:
                        put(name, spec, job.scalars, name, {})
                    continue
                for i, item in enumerate(rows, start=1):
                    for attr, ispec in spec.item_fields.items():
                        path = f"{name}[{i}].{attr}"
                        if res.item_reach.get(path, "true") != "true":
                            continue
                        put(
                            path,
                            ispec,
                            item.fields,
                            attr,
                            dict(list=name, uid=item.uid, attr=attr),
                        )
                continue
            put(name, spec, job.scalars, name, {})
        if not wrote:
            break
    ready = review_ready(job, compiled)
    if job.status in (JobStatus.COLLECTING, JobStatus.REVIEW):
        job.status = JobStatus.REVIEW if ready else JobStatus.COLLECTING
    return ready


# ------------------------------------------------------------------ public


def apply_body(
    job: JobFile, compiled: CompiledTemplate, body: SetBody, *, now: str, today: str
) -> ApplyOutcome:
    """Apply ``body`` as one turn. Appends a ``turn`` event, one event per
    applied or rejected line, gate events, and (at review) default and
    auto-skip entries; sets ``job.status`` and ``job.updated_at``. The caller
    checks the turn first (``turns.check_turn``) and records it after."""
    if job.status in (JobStatus.DONE, JobStatus.CANCELLED):
        raise StateConflict(
            f"job {job.job_id} is {job.status.value}; nothing was applied",
            hint=f"reopen {job.job_id} first" if job.status is JobStatus.DONE else None,
        )
    from coquill_engine.job import events

    today_d = dt.date.fromisoformat(today)
    first = _next_seq(job)
    events.append(
        job,
        "turn",
        at=now,
        turn=body.turn,
        n=body.turn,
        body_sha256=body.body_sha256,
        transport=body.transport,
        lines=len(body.lines),
        asked=list(body.asked),
    )
    ap = _Applier(job, compiled, turn=body.turn, now=now, today=today_d)
    ap.tracker = _GateTracker(job, compiled, ap.res)
    ap.run(body)
    settle(job, compiled, now=now, turn=body.turn, today=today_d, tracker=ap.tracker)
    out = ap.out
    out.changes = list(ap.changes.values())
    out.gates = ap.tracker.changes()
    for g in out.gates:
        kind = {"opened": "gate_opened", "closed": "gate_closed"}.get(
            g.kind, "invalidated"
        )
        events.append(
            job, kind, at=now, turn=body.turn, fields=g.fields, because=g.because
        )
    job.updated_at = now
    out.first_seq = first
    out.last_seq = _last_seq(job)
    return out


def undone_events(job: JobFile) -> Any:
    """Predicate: is this event part of an undone application of a turn?

    Each ``undo`` event names the event range (``first_seq``..``last_seq``)
    of the application it undid, so a turn number redone after an undo is
    applied afresh while the undone application stays out. An undo event
    without a range (none are written now) falls back to the turn number
    while that turn's record is still marked undone."""
    ranges: list[tuple[int, int]] = []
    by_turn: set[int] = set()
    still_undone = {r.n for r in job.turns.values() if r.undone}
    for ev in job.events:
        if ev.kind != "undo":
            continue
        d = ev.data
        if "first_seq" in d and "last_seq" in d:
            ranges.append((int(d["first_seq"]), int(d["last_seq"])))
        elif d.get("undone_turn") in still_undone:
            by_turn.add(d["undone_turn"])

    def excluded(ev: Any) -> bool:
        if ev.turn is not None and ev.turn in by_turn:
            return True
        return any(a <= ev.seq <= b for a, b in ranges)

    return excluded


def _basis_of(spec: FieldSpec, entry: ValueEntry | None, today: Any) -> Any:
    from coquill_engine.values.parse import resolve_default

    # Engine bookkeeping must not change the basis: a default written at
    # review equals "no entry, default", and an optional field auto-skipped
    # at review equals "optional, no entry" (completeness reads it as
    # skipped too).
    if entry is None:
        if spec.default is not None:
            try:
                return resolve_default(spec, today=today)
            except ValueError:
                return None
        return None if spec.required else {"skipped": True}
    if entry.state is ValueState.SKIPPED:
        return {"skipped": True}
    if entry.state is ValueState.SET:
        return entry.value
    return {"state": entry.state.value}


def rule_basis(job: JobFile, compiled: CompiledTemplate, rule: Any) -> dict[str, Any]:
    """What an acknowledgement of ``rule`` is given against, as plain JSON:
    every name the rule reads (``check``, ``when``, ``fields``), with each
    computed name also expanded to the names its expression reads.

    * scalar field: its stored canonical value (default resolved when there
      is no entry; ``{"skipped": true}``; ``{"state": "pending"}`` etc.);
    * list field: a list, one dict per item in order, attr -> the same shape
      (item fields are recorded inside their list, by value, never by uid);
    * computed value: its value in the gate context, canonical
      (``render.context.unwrap`` then ``to_jsonable``), or None when it
      cannot be worked out yet.

    The render package calls this again at check time and compares it with
    :func:`ack_basis` (:func:`ack_holds` does exactly that)."""
    from coquill_engine.render.context import resolve, today_for, unwrap
    from coquill_engine.schema._base import to_jsonable

    today = today_for(compiled)

    def roots(ref: Any) -> list[str]:
        if ref is None:
            return []
        return [n.split(".", 1)[0].split("[", 1)[0] for n in ref.names]

    names = list(
        dict.fromkeys(roots(rule.check) + roots(rule.when) + list(rule.fields))
    )
    seen: list[str] = []
    while names:
        n = names.pop(0)
        if n in seen:
            continue
        seen.append(n)
        comp = compiled.computed.get(n)
        if comp is not None:
            names += roots(comp.expr)
    res = None
    out: dict[str, Any] = {}
    for n in seen:
        spec = compiled.fields.get(n)
        if spec is not None and spec.type is FieldType.LIST:
            rows = job.lists.get(n)
            if rows is None:
                out[n] = _basis_of(spec, job.scalars.get(n), today)
            else:
                out[n] = [
                    {
                        a: _basis_of(ispec, it.fields.get(a), today)
                        for a, ispec in spec.item_fields.items()
                    }
                    for it in rows
                ]
        elif spec is not None:
            out[n] = _basis_of(spec, job.scalars.get(n), today)
        elif n in compiled.computed:
            if res is None:
                res = resolve(job, compiled, mode="gate")
            v = res.context.get(n)
            out[n] = None if v is None else to_jsonable(unwrap(v))
        else:
            out[n] = None
    return to_jsonable(out)


def ack_holds(job: JobFile, compiled: CompiledTemplate, rule_id: str) -> bool:
    """Is the latest acknowledgement of ``rule_id`` still given against the
    values the rule reads now? False when there is no acknowledgement."""
    if not any(a.rule_id == rule_id for a in job.acks):
        return False
    rule = next((r for r in compiled.rules if r.id == rule_id), None)
    basis = ack_basis(job, rule_id)
    if rule is None or basis is None:
        return True
    return basis == rule_basis(job, compiled, rule)


def ack_basis(job: JobFile, rule_id: str) -> dict[str, Any] | None:
    """The values (canonical, as stored) that the latest live acknowledgement
    of ``rule_id`` was given against, or None when it has none. The render
    package compares these with the current values to decide whether the
    acknowledgement still holds."""
    excluded = undone_events(job)
    basis = None
    for ev in job.events:
        if ev.kind == "rule_ack" and ev.data.get("rule_id") == rule_id:
            if not excluded(ev):
                basis = ev.data.get("against")
    return basis


def rebuild(job: JobFile) -> None:
    """Recompute ``scalars``, ``lists`` and ``acks`` from the event log,
    leaving out the events of undone turns (DESIGN.md §9.5)."""
    from coquill_engine.schema._base import from_jsonable

    excluded = undone_events(job)
    scalars: dict[str, ValueEntry] = {}
    lists: dict[str, list[ListItem]] = {}
    acks: list[RuleAck] = []

    def find(name: str, uid: str) -> ListItem | None:
        return next((it for it in lists.get(name, []) if it.uid == uid), None)

    for ev in job.events:
        if excluded(ev):
            continue
        d = ev.data
        if ev.kind in VALUE_EVENTS:
            entry = from_jsonable(ValueEntry, d["entry"])
            entry.seq = ev.seq
            entry.turn = ev.turn
            if "uid" in d:
                item = find(d["list"], d["uid"])
                if item is not None:
                    item.fields[d["attr"]] = entry
            else:
                scalars[d["path"]] = entry
        elif ev.kind == "value_cleared":
            if "uid" in d:
                item = find(d["list"], d["uid"])
                if item is not None:
                    item.fields.pop(d["attr"], None)
            else:
                scalars.pop(d["path"], None)
        elif ev.kind == "item_added":
            lists.setdefault(d["list"], []).append(ListItem(d["uid"]))
        elif ev.kind == "item_removed":
            rows = lists.get(d["list"], [])
            lists[d["list"]] = [it for it in rows if it.uid != d["uid"]]
            if not lists[d["list"]]:
                del lists[d["list"]]
        elif ev.kind == "rule_ack":
            acks = [a for a in acks if a.rule_id != d["rule_id"]]
            acks.append(RuleAck(d["rule_id"], ev.at, ev.turn, d.get("quote")))
    job.scalars = scalars
    job.lists = lists
    job.acks = acks


def undo_last_turn(
    job: JobFile, compiled: CompiledTemplate, *, turn: int | None, now: str
) -> ApplyOutcome:
    """``turn`` given: undo exactly that turn if it is the latest non-undone
    turn; if it is already undone, return an empty outcome (idempotent repeat);
    otherwise StateConflict. ``turn`` None: the latest. Mark the turn undone and recompute values by
    replaying all events except undone turns' (DESIGN.md §9.5). Appends an
    ``undo`` event. StateConflict when there is nothing to undo."""
    from coquill_engine.job import events
    from coquill_engine.render.context import today_for

    if job.status in (JobStatus.DONE, JobStatus.CANCELLED):
        raise StateConflict(
            f"job {job.job_id} is {job.status.value}; nothing to undo",
            hint=f"reopen {job.job_id} first" if job.status is JobStatus.DONE else None,
        )
    live = sorted(
        (rec for rec in job.turns.values() if not rec.undone),
        key=lambda r: (r.first_seq, r.n),
    )
    if turn is not None:
        rec = job.turns.get(str(turn))
        if rec is None:
            raise StateConflict(f"turn {turn} was never applied to {job.job_id}")
        if rec.undone:
            seq = _last_seq(job)
            return ApplyOutcome(first_seq=seq + 1, last_seq=seq)
        if rec is not live[-1]:
            raise StateConflict(
                f"turn {turn} is not the latest turn; undo turn {live[-1].n} first",
                hint="undo works backwards one turn at a time",
            )
    else:
        if not live:
            raise StateConflict(f"nothing to undo in {job.job_id}")
        rec = live[-1]
    before = _snapshot(job)
    tracker = _GateTracker(job, compiled, _resolve(job, compiled))
    first = _next_seq(job)
    rec.undone = True
    events.append(
        job,
        "undo",
        at=now,
        turn=None,
        undone_turn=rec.n,
        first_seq=rec.first_seq,
        last_seq=rec.last_seq,
    )
    rebuild(job)
    cause = f"undo of turn {rec.n}"
    tracker.update(_resolve(job, compiled), cause)
    settle(
        job, compiled, now=now, turn=None, today=today_for(compiled), tracker=tracker
    )
    after = _snapshot(job)
    out = ApplyOutcome()
    for key in sorted(set(before) | set(after), key=str):
        b = before.get(key)
        a = after.get(key)
        spec = _spec_for(compiled, key)
        bd = display_entry(spec, b[1]) if b else None
        ad = display_entry(spec, a[1]) if a else None
        if bd != ad:
            out.changes.append(Change((a or b)[0], bd, ad))  # type: ignore[index]
    out.gates = tracker.changes()
    for g in out.gates:
        kind = {"opened": "gate_opened", "closed": "gate_closed"}.get(
            g.kind, "invalidated"
        )
        events.append(job, kind, at=now, turn=None, fields=g.fields, because=g.because)
    job.updated_at = now
    out.first_seq = first
    out.last_seq = _last_seq(job)
    return out


def _compatible(spec: FieldSpec, src_spec_type: FieldType | None, value: Any) -> bool:
    """Can a canonical value of the source job be used for ``spec``?"""
    from coquill_engine.values.display import wrap

    if src_spec_type is not None and src_spec_type is not spec.type:
        text_like = {FieldType.TEXT, FieldType.TEXT_BLOCK}
        if not (src_spec_type in text_like and spec.type in text_like):
            return False
        if spec.type is FieldType.TEXT and isinstance(value, str) and "\n" in value:
            return False
    if spec.type is FieldType.CHOICE:
        keys = {c.key for c in spec.choices}
        if value not in keys and not spec.open_choice:
            return False
    try:
        wrap(spec.type.value, value, fmt=None, label=spec.name, choices=spec.choices)
    except (ValueError, TypeError, KeyError, ArithmeticError):
        return False
    return True


def copy_from_job(
    job: JobFile,
    source: JobFile,
    compiled: CompiledTemplate,
    *,
    now: str,
    body: SetBody | None = None,
) -> ApplyOutcome:
    """``start --from-job``: matching names and compatible types, source
    ``job:<id>``, state NEEDS_CONFIRM.

    A value the user gives in the same ``start`` body wins over the copied
    one and needs no confirmation: pass that ``body`` and every field (or
    whole list) it assigns, marks pending or skips is not copied. Fields
    already in ``job`` are never overwritten either, so calling this after
    ``apply_body`` has the same effect.

    Values that are SET or NEEDS_CONFIRM in ``source`` are copied when the
    new template has a field of that name whose type can hold the value;
    list items are copied attribute by attribute. A name that matches but
    cannot hold the value is reported as a rejected line (``lineno`` 0).
    Events carry no turn, so undoing the start turn keeps them."""
    from coquill_engine.job import events

    first = _next_seq(job)
    out = ApplyOutcome()
    events.append(job, "imported_from_job", at=now, turn=None, from_job=source.job_id)
    job.from_job = source.job_id
    src = ValueSource(SourceKind.JOB, source.job_id)
    reason = _source_words(src)

    def take(entry: ValueEntry) -> bool:
        return (
            entry.state in (ValueState.SET, ValueState.NEEDS_CONFIRM)
            and entry.value is not None
        )

    def put(
        path: str, spec: FieldSpec, slot: dict, key: str, old: ValueEntry, extra: dict
    ) -> None:
        if not _compatible(spec, None, old.value):
            out.lines.append(
                LineResult(
                    0,
                    path,
                    "rejected",
                    entered=old.entered,
                    reason=f"does not fit this template's {spec.type.value} field",
                )
            )
            return
        entry = ValueEntry(
            old.value,
            old.entered,
            ValueSource(SourceKind.JOB, source.job_id, old.source.quote),
            ValueState.NEEDS_CONFIRM,
            reason,
        )
        ev = events.append(
            job, "value_set", at=now, turn=None, path=path, entry=entry, **extra
        )
        entry.seq = ev.seq
        slot[key] = entry
        out.lines.append(
            LineResult(
                0,
                path,
                "confirm",
                display=display_value(spec, old.value),
                entered=old.entered,
                reason=reason,
            )
        )

    given = {
        ln.path.field
        for ln in (body.lines if body is not None else [])
        if ln.path is not None and ln.kind in ("assign", "pending", "skip")
    }
    for name in compiled.order + [
        n for n in compiled.fields if n not in compiled.order
    ]:
        spec = compiled.fields.get(name)
        if spec is None or name in given:
            continue
        if spec.type is FieldType.LIST:
            if name in job.lists or name in job.scalars:
                continue
            rows = source.lists.get(name) or []
            for i, srow in enumerate(rows, start=1):
                vals = {
                    a: e
                    for a, e in srow.fields.items()
                    if a in spec.item_fields and take(e)
                }
                if not vals:
                    continue
                uid = _item_uid(job, None, i, salt=f"|copy|{source.job_id}|{srow.uid}")
                item = ListItem(uid)
                job.lists.setdefault(name, []).append(item)
                idx = len(job.lists[name])
                events.append(job, "item_added", at=now, turn=None, list=name, uid=uid)
                for attr, e in vals.items():
                    put(
                        f"{name}[{idx}].{attr}",
                        spec.item_fields[attr],
                        item.fields,
                        attr,
                        e,
                        dict(list=name, uid=uid, attr=attr),
                    )
                if not item.fields:
                    job.lists[name].remove(item)
                    if not job.lists[name]:
                        del job.lists[name]
                    events.append(
                        job, "item_removed", at=now, turn=None, list=name, uid=uid
                    )
            continue
        old = source.scalars.get(name)
        if old is None or not take(old) or name in job.scalars:
            continue
        put(name, spec, job.scalars, name, old, {})
    job.updated_at = now
    out.first_seq = first
    out.last_seq = _last_seq(job)
    return out
