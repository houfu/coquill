"""Pre-render completeness and rules (ENG-4). Owner: WP-C3."""

from __future__ import annotations

from typing import Any

from coquill_engine.schema.common import FieldType, Severity
from coquill_engine.schema.compiled import CompiledTemplate, ExprRef, TreeNode
from coquill_engine.schema.job import JobFile, ValueEntry, ValueState
from coquill_engine.schema.lint import Finding
from coquill_engine.schema.response import Gap


def tested_names(compiled: CompiledTemplate) -> set[str]:
    """Names whose value the template (or a field's ``when``) tests: an
    ``if`` test or a reachability condition. A pending value there cannot
    print ``[PENDING: …]``: the branch itself is unknown (``pending_gate``)."""
    out: set[str] = set()

    def add(ref: ExprRef | None, loop_vars: dict[str, str]) -> None:
        if ref is None:
            return
        for n in ref.names:
            head, _, attr = n.partition(".")
            if attr and head in loop_vars:
                out.add(f"{loop_vars[head]}.{attr}")
            else:
                out.add(head)

    def walk(nodes: list[TreeNode], loop_vars: dict[str, str]) -> None:
        for node in nodes:
            if node.kind == "if":
                for br in node.branches:
                    add(br.test, loop_vars)
                    walk(br.body, loop_vars)
            elif node.kind == "for":
                inner = dict(loop_vars)
                if node.target and node.iter:
                    inner[node.target] = node.iter
                walk(node.body, inner)

    walk(compiled.tree, {})
    for name, spec in compiled.fields.items():
        if spec.gates:
            out.add(name)
        if any(o.kind == "test" for o in spec.occurrences):
            out.add(name)
        add(spec.when, {})
        for attr, ispec in spec.item_fields.items():
            if any(o.kind == "test" for o in ispec.occurrences):
                out.add(f"{name}.{attr}")
            add(ispec.when, {spec.loop_var or "item": name})
    return out


def _gap_for(
    path: str,
    label: str,
    entry: ValueEntry | None,
    *,
    required: bool,
    has_default: bool,
    may_stay_pending: bool,
    is_gate: bool,
    draft: bool,
) -> Gap | None:
    if entry is not None and entry.state in (ValueState.SET, ValueState.SKIPPED):
        return None
    if entry is None and (has_default or not required):
        return None
    if draft:
        if is_gate:
            # [PENDING] cannot stand in for a test: the branch is unknown
            return Gap(path, "pending_gate", f"{label}: opens or closes clauses")
        return None
    if is_gate and entry is not None and entry.state is ValueState.PENDING:
        # may_stay_pending does not cover a value that chooses a branch
        return Gap(path, "pending_gate", f"{label}: opens or closes clauses")
    if entry is None:
        return Gap(path, "missing", label)
    if entry.state is ValueState.NEEDS_CONFIRM:
        why = f"{label}: {entry.reason}" if entry.reason else label
        return Gap(path, "confirm", why)
    if may_stay_pending:
        return None
    return Gap(path, "pending", label)


def completeness(
    job: JobFile, compiled: CompiledTemplate, *, draft: bool = False
) -> list[Gap]:
    """Gaps: missing required reachable values, pending (unless draft),
    needs_confirm values (suggested/tool/job/ambiguous: GEN-4), min_items,
    pending gates (even in draft), escalate rules without ack.

    Draft renders (``draft=True``) print ``[PENDING: …]`` for missing,
    pending and unconfirmed values, so only pending gates and unacknowledged
    escalations are gaps then. Error rules are not gaps here: ``render_job``
    adds them from :func:`evaluate_rules`."""
    from coquill_engine.render.context import resolve

    # optional fields with no entry count as skipped, as the render prints them
    res = resolve(job, compiled, mode="gate", skip_optional=True)
    tested = tested_names(compiled)
    gaps: list[Gap] = []
    for name in compiled.order + [
        n for n in compiled.fields if n not in compiled.order
    ]:
        spec = compiled.fields.get(name)
        if spec is None or res.reach.get(name) != "true":
            continue  # closed, or hidden behind a gate (the gate is the gap)
        label = spec.label or name
        if spec.type is FieldType.LIST:
            rows = job.lists.get(name)
            if rows is None:
                entry = job.scalars.get(name)
                bad = invalid_value(spec, entry)
                if bad:
                    gaps.append(_bad_gap(name, bad))
                    continue
                gap = _gap_for(
                    name,
                    label,
                    entry,
                    required=spec.required,
                    has_default=False,
                    may_stay_pending=spec.may_stay_pending,
                    is_gate=name in tested,
                    draft=draft,
                )
                if gap:
                    gaps.append(gap)
                rows = []
                if entry is not None and entry.state is ValueState.SKIPPED:
                    continue
            if spec.min_items and len(rows) < spec.min_items and not draft:
                if spec.required or rows:
                    gaps.append(
                        Gap(
                            name,
                            "min_items",
                            f"{label}: {len(rows)} of at least {spec.min_items}",
                        )
                    )
            for i, item in enumerate(rows, start=1):
                for attr in sorted(set(item.fields) - set(spec.item_fields)):
                    gaps.append(
                        Gap(
                            f"{name}[{i}].{attr}",
                            "missing",
                            f"stored value not usable: {name} items have no "
                            f"field {attr}; set the item again",
                        )
                    )
                for attr, ispec in spec.item_fields.items():
                    path = f"{name}[{i}].{attr}"
                    if res.item_reach.get(path, "true") != "true":
                        continue
                    bad = invalid_value(ispec, item.fields.get(attr))
                    if bad:
                        gaps.append(_bad_gap(path, bad))
                        continue
                    gap = _gap_for(
                        path,
                        f"{ispec.label or attr} ({label} {i})",
                        item.fields.get(attr),
                        required=ispec.required,
                        has_default=ispec.default is not None,
                        may_stay_pending=ispec.may_stay_pending,
                        is_gate=f"{name}.{attr}" in tested,
                        draft=draft,
                    )
                    if gap:
                        gaps.append(gap)
            continue
        bad = invalid_value(spec, job.scalars.get(name))
        if bad:
            gaps.append(_bad_gap(name, bad))
            continue
        gap = _gap_for(
            name,
            label,
            job.scalars.get(name),
            required=spec.required,
            has_default=spec.default is not None,
            may_stay_pending=spec.may_stay_pending,
            is_gate=name in tested,
            draft=draft,
        )
        if gap:
            gaps.append(gap)
    for f in evaluate_rules(job, compiled, _resolved=res):
        if f.code == "RUL002":
            gaps.append(Gap(f.subject or "", "ack", f.message))
    return gaps


def _bad_gap(path: str, why: str) -> Gap:
    return Gap(path, "missing", f"stored value not usable: {why}; set it again")


def invalid_value(spec: Any, entry: ValueEntry | None) -> str | None:
    """Why a stored entry cannot be printed for ``spec`` (F15): an edited or
    imported job file, or choices changed since the answer was given; also a
    required field stored as skipped. None when it is usable (or pending /
    needs_confirm, which are gaps of their own)."""
    from coquill_engine.errors import RenderError
    from coquill_engine.render.context import _wrap
    from coquill_engine.values.normalise import normalise

    if entry is None:
        return None
    if entry.state is ValueState.SKIPPED:
        # only an optional field can be left out (F5: a hand-edited job)
        return "it is marked left out, but it is required" if spec.required else None
    if entry.state is not ValueState.SET:
        return None
    value = entry.value
    if value is None:
        return "it is empty (null)"
    if spec.type in (FieldType.TEXT, FieldType.TEXT_BLOCK, FieldType.EMAIL):
        if not isinstance(value, str):
            return f"it is not text ({type(value).__name__})"
        try:
            text = normalise(value, spec.type).text
        except Exception:  # noqa: BLE001 - EncodingRefused
            return "it has lost characters (NUL or U+FFFD)"
        if spec.required and not text.strip():
            return "it is empty"
        return None
    if spec.type is FieldType.CHOICE:
        keys = [c.key for c in spec.choices]
        if not isinstance(value, str) or (keys and value not in keys):
            return f"{value!r} is not one of {', '.join(keys) or 'the choices'}"
        return None
    if spec.type is FieldType.LIST:
        return None
    try:
        _wrap(spec, value, False)
    except RenderError as exc:
        return exc.message
    return None


def _not_evaluable(names: list[str], res: Any) -> bool:
    """A rule reading a skipped, pending, unanswered or closed value is not
    evaluated yet (it neither fails nor passes)."""
    from coquill_engine.values.display import SkippedValue

    for n in names:
        root = n.split(".", 1)[0].split("[", 1)[0]
        if root not in res.answered or root not in res.context:
            return True
        if isinstance(res.context[root], SkippedValue):
            return True
    return False


def _rule_inputs(rule: Any, compiled: CompiledTemplate) -> set[str]:
    """Top-level names a rule reads, computed values expanded to theirs."""
    todo = list(rule.check.names) + (list(rule.when.names) if rule.when else [])
    seen: set[str] = set()
    while todo:
        root = todo.pop().split(".", 1)[0].split("[", 1)[0]
        if root in seen:
            continue
        seen.add(root)
        comp = compiled.computed.get(root)
        if comp is not None:
            todo.extend(comp.expr.names)
    return {n for n in seen if n not in compiled.computed}


def _entries(job: JobFile, name: str) -> list[ValueEntry]:
    out = [job.scalars[name]] if name in job.scalars else []
    for item in job.lists.get(name, []):
        out.extend(item.fields.values())
    return out


def ack_covers(job: JobFile, rule: Any, compiled: CompiledTemplate) -> bool:
    """An acknowledgement covers the rule at the values it was given
    against: when any value the rule reads differs from the basis stored on
    the acknowledgement (``job.apply.ack_basis``), the rule needs
    acknowledging again. An ack with no stored basis (an older job file)
    falls back to the log: a value changed by a later event outside the
    acknowledging turn lapses it."""
    from coquill_engine.schema._base import to_jsonable

    acks = [a for a in job.acks if a.rule_id == rule.id]
    if not acks:
        return False
    ack = acks[-1]
    event = next(
        (
            e
            for e in reversed(job.events)
            if e.kind == "rule_ack"
            and (e.data.get("rule_id") or e.data.get("rule")) == rule.id
        ),
        None,
    )
    names = _rule_inputs(rule, compiled)
    from coquill_engine.job.apply import ack_basis

    stored = ack_basis(job, rule.id)  # F: the values the ack was given against
    if isinstance(stored, dict):
        for n in sorted(set(stored) | names):
            entry = job.scalars.get(n)
            now = (
                (entry.value if entry is not None else None)
                if n not in job.lists
                else to_jsonable(job.lists.get(n))
            )
            if stored.get(n) != now:
                return False
        return True
    if event is None:
        return True  # no log to compare against (an imported job): trust it
    for n in names:
        for e in _entries(job, n):
            if ack.turn is not None and e.turn == ack.turn:
                continue  # set in the same message as the acknowledgement
            if e.seq > event.seq:
                return False
    return True


def evaluate_rules(
    job: JobFile, compiled: CompiledTemplate, *, _resolved=None
) -> list[Finding]:
    """RUL001 per failed rule (severity = rule severity); RUL002 for an
    unacknowledged failed escalate rule.

    A rule is evaluated only when its ``when`` is TRUE and its ``check`` is
    TRUE or FALSE over the gate context (DESIGN.md §5.3); a check that reads
    an unanswered, pending, closed or skipped value is not evaluated yet:
    that is decided from the names it reads, before evaluating."""
    from coquill_engine.expr.evaluate import Truth, truth
    from coquill_engine.lint.registry import make
    from coquill_engine.render.context import resolve
    from coquill_engine.values.display import PendingGate

    res = _resolved or resolve(job, compiled, mode="gate")
    findings: list[Finding] = []
    for rule in compiled.rules:
        names = list(rule.check.names) + (list(rule.when.names) if rule.when else [])
        if _not_evaluable(names, res):
            continue
        try:
            if rule.when is not None:
                if truth(rule.when, res.context, answered=res.answered) is not (
                    Truth.TRUE
                ):
                    continue
            t = truth(rule.check, res.context, answered=res.answered)
        except (TypeError, ArithmeticError, PendingGate):
            continue  # e.g. ordering a skipped value: not evaluated
        if t is not Truth.FALSE:
            continue
        findings.append(
            make(
                "RUL001",
                subject=rule.id,
                severity=rule.severity,
                message=rule.message,
                rule=rule.id,
                fields=list(rule.fields),
                acknowledged=(
                    ack_covers(job, rule, compiled)
                    if rule.severity is Severity.ESCALATE
                    else None
                ),
            )
        )
        if rule.severity is Severity.ESCALATE and not ack_covers(job, rule, compiled):
            findings.append(
                make("RUL002", subject=rule.id, rule=rule.id, message=rule.message)
            )
    return findings
