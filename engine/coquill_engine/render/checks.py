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
    # DESIGN §23: a field read by a computed value that a condition tests is
    # a gate too, through other computed values as well.
    todo = [n for n in out if n in compiled.computed]
    seen: set[str] = set()
    while todo:
        cname = todo.pop()
        if cname in seen:
            continue
        seen.add(cname)
        for n in compiled.computed[cname].expr.names:
            root = n.split(".", 1)[0].split("[", 1)[0]
            out.add(root)
            if root in compiled.computed:
                todo.append(root)
    return out


def _gap_for(
    path: str,
    label: str,
    entry: ValueEntry | None,
    *,
    required: bool,
    has_default: bool,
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
        # a pending value that chooses a branch
        return Gap(path, "pending_gate", f"{label}: opens or closes clauses")
    if entry is None:
        return Gap(path, "missing", label)
    if entry.state is ValueState.NEEDS_CONFIRM:
        why = f"{label}: {entry.reason}" if entry.reason else label
        return Gap(path, "confirm", why)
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


def _is_empty_test(node: Any, skipped: set[str]) -> bool:
    """``x == ''`` / ``x != ''`` (either order) with ``x`` a skipped value:
    the one comparison with a skipped value that is decided (DESIGN §25)."""
    if node.op != "cmp" or node.value not in ("==", "!=") or len(node.args) != 2:
        return False
    a, b = node.args
    for name, other in ((a, b), (b, a)):
        if (
            name.op == "name"
            and name.value in skipped
            and other.op == "const"
            and other.value == ""
        ):
            return True
    return False


def rule_truth(ref: ExprRef, res: Any) -> Any:
    """Three-valued truth of a rule's ``check`` or ``when`` (DESIGN §4.3a,
    §25). A leaf reading an unanswered, pending or closed value is UNKNOWN; a
    leaf reading a skipped value is UNKNOWN too, except ``x == ''`` /
    ``x != ''``, which is evaluated as the template evaluates it.
    ``and``/``or``/``not`` follow Kleene logic. A leaf that cannot be
    evaluated raises (the caller turns that into a refusal)."""
    from coquill_engine.expr import model
    from coquill_engine.expr.evaluate import Truth, value
    from coquill_engine.values.display import SkippedValue

    skipped = {n for n, v in res.context.items() if isinstance(v, SkippedValue)}
    tree = model.parse(ref.src, loop_vars=frozenset(), allow_arith=True)

    def tri(node: Any) -> Any:
        if node.op in ("and", "or"):
            seen_unknown = False
            stop = Truth.FALSE if node.op == "and" else Truth.TRUE
            for arg in node.args:
                t = tri(arg)
                if t is stop:
                    return stop
                seen_unknown |= t is Truth.UNKNOWN
            if seen_unknown:
                return Truth.UNKNOWN
            return Truth.TRUE if node.op == "and" else Truth.FALSE
        if node.op == "not":
            t = tri(node.args[0])
            if t is Truth.UNKNOWN:
                return t
            return Truth.FALSE if t is Truth.TRUE else Truth.TRUE
        roots = {n.split(".", 1)[0].split("[", 1)[0] for n in model.names(node)}
        if any(r not in res.answered or r not in res.context for r in roots):
            return Truth.UNKNOWN
        if roots & skipped and not _is_empty_test(node, skipped):
            return Truth.UNKNOWN
        src = model.to_source(node)
        result = value(ExprRef(src, sorted(roots)), res.context)
        return Truth.TRUE if result else Truth.FALSE

    def unknown(node: Any) -> bool:
        if node.op in ("and", "or", "not"):
            return any(unknown(a) for a in node.args)
        roots = {n.split(".", 1)[0].split("[", 1)[0] for n in model.names(node)}
        if any(r not in res.answered or r not in res.context for r in roots):
            return True
        return bool(roots & skipped) and not _is_empty_test(node, skipped)

    if unknown(tree):
        return Truth.UNKNOWN
    return tri(tree)


def _type_name(name: str, compiled: CompiledTemplate) -> str:
    root = name.split(".", 1)[0].split("[", 1)[0]
    if root in compiled.fields:
        return compiled.fields[root].type.value
    comp = compiled.computed.get(root)
    if comp is not None:
        return comp.type.value if comp.type else "computed"
    return "unknown"


def ack_covers(job: JobFile, rule: Any, compiled: CompiledTemplate) -> bool:
    """An acknowledgement covers the rule at the values it was given against
    (scalars, lists by value, computed values with their inputs); when any of
    them has changed since, the rule needs acknowledging again. The basis and
    the comparison are package F's (``job.apply.ack_holds``), so the
    interview and the render cannot disagree."""
    from coquill_engine.job.apply import ack_holds

    return ack_holds(job, compiled, rule.id)


def evaluate_rules(
    job: JobFile, compiled: CompiledTemplate, *, _resolved=None
) -> list[Finding]:
    """RUL001 per failed rule (severity = rule severity); RUL002 for an
    unacknowledged failed escalate rule.

    A rule is evaluated only when its ``when`` is TRUE and its ``check`` is
    TRUE or FALSE over the gate context (:func:`rule_truth`): a leaf that
    reads an unanswered, pending, closed or skipped value is unknown, except
    a skipped value compared with ``''`` (DESIGN §25)."""
    from coquill_engine.expr.evaluate import Truth
    from coquill_engine.lint.registry import make
    from coquill_engine.render.context import resolve
    from coquill_engine.values.display import PendingGate

    res = _resolved or resolve(job, compiled, mode="gate")
    findings: list[Finding] = []
    for rule in compiled.rules:
        names = list(rule.check.names) + (list(rule.when.names) if rule.when else [])
        try:
            if rule.when is not None:
                if rule_truth(rule.when, res) is not Truth.TRUE:
                    continue
            t = rule_truth(rule.check, res)
        except PendingGate:
            continue  # a pending value: not evaluated yet
        except (TypeError, ArithmeticError, ValueError) as exc:
            # A rule that cannot be evaluated is a refusal, never a pass or
            # a skip: name the rule, the fields and their types.
            typed = {n: _type_name(n, compiled) for n in dict.fromkeys(names)}
            findings.append(
                make(
                    "RUL001",
                    subject=rule.id,
                    severity=Severity.ERROR,
                    message=(
                        f"rule {rule.id} cannot be checked: "
                        + ", ".join(f"{n} ({t})" for n, t in typed.items())
                        + " cannot be compared or combined; fix the pack"
                    ),
                    rule=rule.id,
                    fields=list(typed),
                    types=typed,
                    evaluation_error=f"{type(exc).__name__}: {exc}",
                )
            )
            continue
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
