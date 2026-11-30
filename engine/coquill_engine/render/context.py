"""Build the ONE context used by gate evaluation, rules and rendering
(DESIGN.md §5.2). Owner: WP-C3. Stdlib + values.

The renderer takes a ``schema.job.JobFile`` (in memory) and a
``CompiledTemplate``; it never touches the job store.

One internal pass (:func:`resolve`) yields the context, the ``answered`` set,
the closed names and every field's reachability together, so the context and
``answered`` can never disagree (``expr.evaluate.truth`` treats an answered
name missing from the context as a bug).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from coquill_engine.errors import IncompleteError, RenderError
from coquill_engine.schema.common import FieldType
from coquill_engine.schema.compiled import CompiledTemplate, FieldSpec
from coquill_engine.schema.job import JobFile, ValueEntry, ValueState
from coquill_engine.schema.response import Gap

MODES = ("final", "draft", "gate")


# --------------------------------------------------------------- arithmetic


def _num_operand(other: Any) -> Any:
    if isinstance(other, bool):
        return NotImplemented
    if isinstance(other, float):
        return Decimal(repr(other))
    if isinstance(other, (int, Decimal)):
        return Decimal(other)
    return NotImplemented


class Num(Decimal):
    """A canonical number inside a computed expression. Wrappers have no
    arithmetic (DESIGN.md §8.5), so computed values see canonical values; this
    Decimal also accepts Jinja's float literals (``fee * 1.09``) by reading
    them as their decimal text instead of raising TypeError."""

    def _op(self, other: Any, name: str, reverse: bool = False) -> Any:
        o = _num_operand(other)
        if o is NotImplemented:
            return NotImplemented
        a, b = (o, Decimal(self)) if reverse else (Decimal(self), o)
        return Num(getattr(Decimal, name)(a, b))

    def __add__(self, o: Any) -> Any:
        return self._op(o, "__add__")

    def __radd__(self, o: Any) -> Any:
        return self._op(o, "__add__", True)

    def __sub__(self, o: Any) -> Any:
        return self._op(o, "__sub__")

    def __rsub__(self, o: Any) -> Any:
        return self._op(o, "__sub__", True)

    def __mul__(self, o: Any) -> Any:
        return self._op(o, "__mul__")

    def __rmul__(self, o: Any) -> Any:
        return self._op(o, "__mul__", True)

    def __truediv__(self, o: Any) -> Any:
        return self._op(o, "__truediv__")

    def __rtruediv__(self, o: Any) -> Any:
        return self._op(o, "__truediv__", True)

    def __neg__(self) -> Any:
        return Num(-Decimal(self))

    def __pos__(self) -> Any:
        return self


class Item:
    """One list item in the context (DESIGN.md §5.2). Attribute access
    resolves only to the item's own fields: ``item.items`` or ``item.copy``
    is that field, never a dict method, and a name the item lacks is an
    AttributeError, which Jinja turns into an undefined value (StrictUndefined
    then refuses it). The fields themselves sit behind an underscore name,
    which the sandbox never lets a template reach. An item cannot be printed
    as a whole."""

    __slots__ = ("_fields",)

    def __init__(self, fields: dict[str, Any]) -> None:
        object.__setattr__(self, "_fields", dict(fields))

    def __getattr__(self, name: str) -> Any:
        fields = object.__getattribute__(self, "_fields")
        if name in fields:
            return fields[name]
        raise AttributeError(name)

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("a list item is read-only")

    def __repr__(self) -> str:
        return f"Item({object.__getattribute__(self, '_fields')!r})"

    def __str__(self) -> str:
        raise TypeError("a list item cannot be printed; print one of its fields")


def item_fields(item: Any) -> dict[str, Any]:
    """The fields of an :class:`Item` (engine code only)."""
    return object.__getattribute__(item, "_fields")


def unwrap(value: Any) -> Any:
    """A context value as the canonical value computed expressions work on:
    numbers and money amounts as :class:`Num`, dates as ``date``, booleans as
    ``bool``, choices as the key, text as ``str``; lists of item dicts
    recursively. Skipped and pending placeholders are kept (they refuse
    arithmetic and comparison themselves)."""
    from coquill_engine.values import display as d

    if isinstance(value, d.MoneyValue):
        return Num(value.canonical[0])
    if isinstance(value, d.NumberValue):
        return Num(value.canonical)
    if isinstance(value, (d.DateValue, d.BoolValue, d.ChoiceValue)):
        return value.canonical
    if isinstance(value, d.TextValue):
        return str.__str__(value)
    if isinstance(value, list):
        return [unwrap(v) for v in value]
    if isinstance(value, Item):
        return Item({k: unwrap(v) for k, v in item_fields(value).items()})
    if isinstance(value, dict):
        return {k: unwrap(v) for k, v in value.items()}
    return value


# ------------------------------------------------------------------ resolve


@dataclass
class Resolved:
    """Everything one pass over the job knows.

    ``context``: the mode's context. ``answered``: names (and item paths)
    answered and not closed, plus computed names evaluated. ``closed``: names
    and item paths whose ``when`` is FALSE. ``reach``: top-level field ->
    Truth value name (``true``/``false``/``unknown``). ``item_reach``: item
    path -> Truth value name. ``pending``: names and item paths printed as
    ``[PENDING: …]`` in this context. ``gaps``: final mode's missing values
    (raised as IncompleteError by :func:`build_context`)."""

    context: dict[str, Any] = field(default_factory=dict)
    answered: set[str] = field(default_factory=set)
    closed: set[str] = field(default_factory=set)
    reach: dict[str, str] = field(default_factory=dict)
    item_reach: dict[str, str] = field(default_factory=dict)
    pending: set[str] = field(default_factory=set)
    gaps: list[Gap] = field(default_factory=list)
    computed_errors: dict[str, str] = field(default_factory=dict)


def today_for(compiled: CompiledTemplate | None) -> dt.date:
    """Today in the pack's timezone (``COQUILL_NOW`` honoured)."""
    from coquill_engine import util

    now = util.utc_now()
    tzname = (compiled.overlay.timezone if compiled else None) or "Asia/Singapore"
    try:
        from zoneinfo import ZoneInfo

        tz: dt.tzinfo = ZoneInfo(tzname)
    except Exception:  # noqa: BLE001 - no tz data on the host
        tz = dt.timezone(dt.timedelta(hours=8))
    return now.astimezone(tz).date()


def _wrap(spec: FieldSpec, canonical: Any, mark: bool) -> Any:
    from coquill_engine.errors import EncodingRefused
    from coquill_engine.values.display import wrap
    from coquill_engine.values.normalise import normalise

    if spec.type in (FieldType.TEXT, FieldType.TEXT_BLOCK, FieldType.EMAIL):
        if not isinstance(canonical, str):
            # a text value is a string in the job file (D6: never a bool)
            raise RenderError(
                f"the stored value of {spec.name} is not text "
                f"({type(canonical).__name__}); set it again",
                details={"field": spec.name, "value": repr(canonical)[:200]},
            )
        # Values are normalised when stored; doing it again here means no
        # control character reaches the renderer even from an edited or
        # imported job file (ENG-3, report 13 item 2).
        try:
            canonical = normalise(str(canonical), spec.type).text
        except EncodingRefused as exc:
            raise RenderError(
                f"the stored value of {spec.name} has lost characters "
                f"({exc.message}); set it again",
                details={"field": spec.name},
            ) from None
    try:
        return wrap(
            spec.type.value,
            canonical,
            fmt=spec.format,
            label=spec.label or spec.name,
            display_mode=spec.display,
            mark=mark,
            choices=spec.choices,
        )
    except (TypeError, ValueError, KeyError, InvalidOperation) as exc:
        raise RenderError(
            f"the stored value of {spec.name} cannot be used as a "
            f"{spec.type.value}: {exc}",
            details={"field": spec.name, "value": repr(canonical)[:200]},
        ) from None


def _base_value(
    spec: FieldSpec, entry: ValueEntry | None, today: dt.date, mark: bool
) -> tuple[bool, Any]:
    """(answered, value) of a non-list field from its entry or default."""
    from coquill_engine.values import display as d
    from coquill_engine.values.parse import resolve_default

    if entry is not None:
        if entry.state is ValueState.SET:
            return True, _wrap(spec, entry.value, mark)
        if entry.state is ValueState.SKIPPED:
            return True, d.skipped(mark=mark)
        return False, None
    if spec.default is not None:
        try:
            canonical = resolve_default(spec, today=today)
        except ValueError as exc:
            raise RenderError(
                f"the author's default for {spec.name} is not usable: {exc}",
                details={"field": spec.name},
            ) from None
        if canonical is not None:
            return True, _wrap(spec, canonical, mark)
    return False, None


def _list_answered(job: JobFile, name: str) -> bool:
    if name in job.lists:
        return True
    entry = job.scalars.get(name)
    return entry is not None and entry.state in (ValueState.SET, ValueState.SKIPPED)


def _label(spec: FieldSpec) -> str:
    return spec.label or spec.name


def _item_label(lspec: FieldSpec, ispec: FieldSpec, index: int) -> str:
    return f"{_label(ispec)} ({_label(lspec)} {index})"


def _missing_reason(entry: ValueEntry | None) -> str:
    if entry is None:
        return "missing"
    if entry.state is ValueState.NEEDS_CONFIRM:
        return "confirm"
    return "pending"


def resolve(
    job: JobFile,
    compiled: CompiledTemplate,
    *,
    mode: str = "final",
    mark: bool = False,
    skip_optional: bool | None = None,
) -> Resolved:
    """The single pass behind :func:`build_context`, :func:`answered`,
    ``render.checks`` and the renderer (see :class:`Resolved`).

    ``skip_optional`` (default: True for final and draft, False for gate)
    treats an optional field with no entry and no default as skipped *before*
    reachability is worked out, exactly as the document will print it, so a
    branch such as ``{% if not optional_flag %}`` opens the same way for
    ``completeness`` (which passes True) and for the render."""
    from coquill_engine.expr.evaluate import Truth, truth, truth_for_item
    from coquill_engine.values import display as d

    if mode not in MODES:
        raise ValueError(f"unknown context mode {mode!r}")
    today = today_for(compiled)
    res = Resolved()
    if skip_optional is None:
        skip_optional = mode != "gate"

    # 1. answered values (gate form: wrappers, unanswered absent) -------------
    base: dict[str, Any] = {}
    base_answered: set[str] = set()
    items: dict[str, list[dict[str, Any]]] = {}
    for name, spec in compiled.fields.items():
        if spec.type is FieldType.LIST:
            if not _list_answered(job, name):
                if skip_optional and not spec.required:
                    base_answered.add(name)
                    items[name] = []
                continue
            base_answered.add(name)
            rows: list[dict[str, Any]] = []
            for i, item in enumerate(job.lists.get(name, []), start=1):
                row: dict[str, Any] = {}
                for attr, ispec in spec.item_fields.items():
                    ent = item.fields.get(attr)
                    ok, val = _base_value(ispec, ent, today, mark)
                    if not ok and _as_skipped(skip_optional, ispec, ent):
                        ok, val = True, d.skipped(mark=mark)
                    if ok:
                        row[attr] = val
                        base_answered.add(f"{name}[{i}].{attr}")
                rows.append(row)
            items[name] = rows
            continue
        ent = job.scalars.get(name)
        ok, val = _base_value(spec, ent, today, mark)
        if not ok and _as_skipped(skip_optional, spec, ent):
            ok, val = True, d.skipped(mark=mark)
        if ok:
            base[name] = val
            base_answered.add(name)

    # 2. closed branches, to a fixpoint ---------------------------------------
    def gate_context(closed: set[str]) -> dict[str, Any]:
        ctx = {n: v for n, v in base.items() if n not in closed}
        for n, rows in items.items():
            if n in closed:
                continue
            ctx[n] = [
                Item({a: v for a, v in row.items() if f"{n}[{i}].{a}" not in closed})
                for i, row in enumerate(rows, start=1)
            ]
        return ctx

    def safe(fn, *a, **k) -> Truth:
        try:
            return fn(*a, **k)
        except (TypeError, d.PendingGate):
            # e.g. ordering a skipped value: not decidable, so not closed
            return Truth.UNKNOWN

    closed: set[str] = set()
    reach: dict[str, Truth] = {}
    item_reach: dict[str, Truth] = {}
    for _ in range(len(compiled.fields) + 2):
        ans = {a for a in base_answered if a not in closed and _root(a) not in closed}
        ctx = gate_context(closed)
        reach = {}
        item_reach = {}
        new_closed = set(closed)
        for name, spec in compiled.fields.items():
            t = (
                Truth.TRUE
                if spec.when is None
                else safe(truth, spec.when, ctx, answered=ans)
            )
            reach[name] = t
            if t is Truth.FALSE:
                new_closed.add(name)
            if spec.type is not FieldType.LIST or name not in items:
                continue
            for i in range(1, len(items[name]) + 1):
                for attr, ispec in spec.item_fields.items():
                    path = f"{name}[{i}].{attr}"
                    it = (
                        Truth.TRUE
                        if ispec.when is None
                        else safe(
                            truth_for_item,
                            ispec.when,
                            ctx,
                            answered=ans,
                            list_name=name,
                            index=i,
                            loop_var=spec.loop_var or "item",
                        )
                    )
                    item_reach[path] = it
                    if it is Truth.FALSE:
                        new_closed.add(path)
        if new_closed == closed:
            break
        closed = new_closed
    res.closed = closed
    res.reach = {n: t.value for n, t in reach.items()}
    res.item_reach = {p: t.value for p, t in item_reach.items()}
    answered_now = {
        a for a in base_answered if a not in closed and _root(a) not in closed
    }

    # 3. the mode's context ----------------------------------------------------
    if mode == "gate":
        ctx = gate_context(closed)
    else:
        ctx = {}
        draft = mode == "draft"
        for name, spec in compiled.fields.items():
            if name in closed:
                continue
            t = reach.get(name, Truth.TRUE)
            if spec.type is FieldType.LIST:
                ctx_rows = _list_rows(
                    job, spec, items.get(name), closed, draft, mark, res, t
                )
                if ctx_rows is not None:
                    ctx[name] = ctx_rows
                continue
            if name in base:
                ctx[name] = base[name]
                continue
            entry = job.scalars.get(name)
            if draft:
                if entry is None and not spec.required:
                    ctx[name] = d.skipped(mark=mark)
                else:
                    ctx[name] = d.pending(_label(spec), mark=mark)
                    res.pending.add(name)
                continue
            # final
            if (
                spec.may_stay_pending
                and entry is not None
                and entry.state is ValueState.PENDING
            ):
                ctx[name] = d.pending(_label(spec), mark=mark)
                res.pending.add(name)
            elif entry is None and not spec.required:
                # optional, never reached review (fill): the auto-skip it
                # would get there; the job is not mutated here
                ctx[name] = d.skipped(mark=mark)
            elif t is Truth.TRUE:
                res.gaps.append(Gap(name, _missing_reason(entry), _label(spec)))
            # UNKNOWN: hidden behind an unanswered gate (that gate is a gap)

    # 4. computed values, in declaration order -------------------------------
    _computed(compiled, ctx, answered_now, mode, mark, res)
    res.context = ctx
    res.answered = answered_now
    return res


def _as_skipped(skip_optional: bool, spec: FieldSpec, entry: Any) -> bool:
    return (
        skip_optional and entry is None and not spec.required and spec.default is None
    )


def _root(path: str) -> str:
    return path.split("[", 1)[0]


def _list_rows(
    job: JobFile,
    spec: FieldSpec,
    rows: list[dict[str, Any]] | None,
    closed: set[str],
    draft: bool,
    mark: bool,
    res: Resolved,
    t: Any,
) -> list[dict[str, Any]] | None:
    from coquill_engine.expr.evaluate import Truth
    from coquill_engine.values import display as d

    name = spec.name
    if rows is None:
        if draft and spec.required:
            # one placeholder item, so the loop prints [PENDING: …], not nothing
            placeholder = {}
            for attr, ispec in spec.item_fields.items():
                placeholder[attr] = d.pending(_item_label(spec, ispec, 1), mark=mark)
                res.pending.add(f"{name}[1].{attr}")
            return [Item(placeholder)]
        if draft or not spec.required:
            return []
        if t is Truth.TRUE:
            res.gaps.append(Gap(name, "missing", _label(spec)))
        return None
    out: list[dict[str, Any]] = []
    stored = job.lists.get(name, [])
    for i, row in enumerate(rows, start=1):
        new: dict[str, Any] = {}
        for attr, ispec in spec.item_fields.items():
            path = f"{name}[{i}].{attr}"
            if path in closed:
                continue
            if attr in row:
                new[attr] = row[attr]
                continue
            entry = stored[i - 1].fields.get(attr) if i - 1 < len(stored) else None
            label = _item_label(spec, ispec, i)
            if draft:
                if entry is None and not ispec.required:
                    new[attr] = d.skipped(mark=mark)
                else:
                    new[attr] = d.pending(label, mark=mark)
                    res.pending.add(path)
            elif (
                ispec.may_stay_pending
                and entry is not None
                and entry.state is ValueState.PENDING
            ):
                new[attr] = d.pending(label, mark=mark)
                res.pending.add(path)
            elif entry is None and not ispec.required:
                new[attr] = d.skipped(mark=mark)
            elif res.item_reach.get(path, "true") == "true":
                res.gaps.append(Gap(path, _missing_reason(entry), label))
        out.append(Item(new))
    return out


def _computed(
    compiled: CompiledTemplate,
    ctx: dict[str, Any],
    answered_now: set[str],
    mode: str,
    mark: bool,
    res: Resolved,
) -> None:
    from coquill_engine.expr.evaluate import value as evaluate_value
    from coquill_engine.values import display as d

    for cname, comp in compiled.computed.items():
        roots = {_root(n.split(".", 1)[0]) for n in comp.expr.names}
        if any(r not in ctx for r in roots):
            continue  # reads a closed or (gate mode) unanswered value: absent
        if mode == "gate" and any(r not in answered_now for r in roots):
            continue
        if any(_has_pending(ctx[r]) for r in roots):
            if mode != "gate":
                ctx[cname] = d.pending(cname, mark=mark)
                res.pending.add(cname)
            continue
        canon = {n: unwrap(v) for n, v in ctx.items()}
        try:
            _one_currency([ctx[r] for r in roots])
            result = evaluate_value(comp.expr, canon)
            wrapped = _type_computed(comp, result, roots, ctx, mark)
        except (
            TypeError,
            ValueError,
            ArithmeticError,
            d.PendingGate,
            RenderError,
        ) as exc:
            if mode == "gate":
                res.computed_errors[cname] = str(exc)
                continue
            raise RenderError(
                f"computed value {cname} ({comp.expr.src}) cannot be worked "
                f"out: {exc}",
                details={"computed": cname, "expr": comp.expr.src},
            ) from None
        ctx[cname] = wrapped
        answered_now.add(cname)


def _has_pending(value: Any) -> bool:
    from coquill_engine.values.display import PendingValue

    if isinstance(value, PendingValue):
        return True
    if isinstance(value, list):
        return any(_has_pending(v) for v in value)
    if isinstance(value, Item):
        return any(_has_pending(v) for v in item_fields(value).values())
    if isinstance(value, dict):
        return any(_has_pending(v) for v in value.values())
    return False


def _one_currency(values: list[Any]) -> None:
    """Unwrapped money is a bare amount, so inputs in two currencies would be
    added silently: refuse instead."""
    currencies = sorted({v.canonical[1] for v in _money_inputs(values)})
    if len(currencies) > 1:
        raise ValueError(
            "its money inputs are in different currencies ("
            + ", ".join(currencies)
            + "); convert them first"
        )


def _money_inputs(values: list[Any]) -> list[Any]:
    from coquill_engine.values.display import MoneyValue

    found: list[Any] = []
    for v in values:
        if isinstance(v, MoneyValue):
            found.append(v)
        elif isinstance(v, list):
            found.extend(_money_inputs(v))
        elif isinstance(v, Item):
            found.extend(_money_inputs(list(item_fields(v).values())))
        elif isinstance(v, dict):
            found.extend(_money_inputs(list(v.values())))
    return found


def _type_computed(
    comp: Any, result: Any, roots: set[str], ctx: dict[str, Any], mark: bool
) -> Any:
    from coquill_engine.values import display as d

    if result is None:
        raise ValueError("the expression gave no value")
    if isinstance(result, float):
        result = Decimal(repr(result))
    if isinstance(result, Num):
        result = Decimal(result)
    ctype = comp.type.value if comp.type is not None else None
    if ctype is None:
        if mark and isinstance(result, str) and not isinstance(result, d.TextValue):
            return d.TextValue(result, True)
        return result
    if ctype == "money":
        currencies = sorted(
            {v.canonical[1] for v in _money_inputs([ctx.get(r) for r in roots])}
        )
        if len(currencies) > 1:
            raise ValueError(
                "its money inputs are in different currencies ("
                + ", ".join(currencies)
                + "); convert them first"
            )
        currency = currencies[0] if currencies else None
        if currency is None:
            raise ValueError("a money value needs a money input to take its currency")
        canonical: Any = (Decimal(result), currency)
    elif ctype in ("text", "text_block", "email"):
        canonical = str(result)
    else:
        canonical = result
    return d.wrap(
        ctype, canonical, fmt=comp.format, label=comp.name, mark=mark, choices=None
    )


# ------------------------------------------------------------------- public


def build_context(
    job: JobFile, compiled: CompiledTemplate, *, mode: str = "final", mark: bool = False
) -> dict[str, Any]:
    """``mode``:
    * ``final``: every reachable required value must be SET (else IncompleteError);
      unreachable fields are *absent* from the context (StrictUndefined then
      proves no closed branch printed them).
    * ``draft``: pending/missing reachable values become PendingValue.
    * ``gate``: interview-time; unanswered names are simply absent; callers use
      ``expr.evaluate.truth`` with ``answered``.
    Values are wrapped by ``values.display.wrap``; lists are lists of dicts of
    wrappers; computed values are evaluated last, in declaration order.
    ``mark`` sets review-copy sentinels."""
    res = resolve(job, compiled, mode=mode, mark=mark)
    if res.gaps:
        from coquill_engine.schema._base import to_jsonable

        names = ", ".join(g.field for g in res.gaps)
        raise IncompleteError(
            f"{len(res.gaps)} value(s) still needed: {names}",
            details={"gaps": [to_jsonable(g) for g in res.gaps]},
        )
    return res.context


def answered(job: JobFile, compiled: CompiledTemplate | None = None) -> set[str]:
    """Names whose entry state is SET or SKIPPED (falsy), plus every field
    with an author default and no entry (answered by its default from the
    start; DESIGN.md §5.3). Item fields as ``<list>[<i>].<attr>``.

    Defaults and closed branches need the compiled template: with
    ``compiled`` (C3 addition, see the WP-C3 report) the result is exactly the
    set ``build_context(mode="gate")`` was built from (closed names removed,
    evaluated computed names added). Without it, only the job's own SET and
    SKIPPED entries are known."""
    if compiled is not None:
        return resolve(job, compiled, mode="gate").answered
    out: set[str] = set()
    ok = (ValueState.SET, ValueState.SKIPPED)
    for name, entry in job.scalars.items():
        if entry.state in ok:
            out.add(name)
    for name, rows in job.lists.items():
        out.add(name)
        for i, item in enumerate(rows, start=1):
            for attr, entry in item.fields.items():
                if entry.state in ok:
                    out.add(f"{name}[{i}].{attr}")
    return out
