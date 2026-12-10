"""Restricted expression AST, built from Jinja nodes. Stdlib only.

Supported: Name, Attr (loop var . attr), Const (str, int, float, bool, None),
ListConst, Compare (== != < <= > >=), In (x in [...]), Not, And, Or,
Filter (fixed set only, in tests and computed values), Loop (loop.index/first/last),
and, in overlay computed values only, Arith (+ - * /).
Anything else raises ``UnsupportedExpression`` carrying the TPL015 data.

Normal form (so that ``parse(to_source(e)) == e``): ``and``/``or`` are n-ary
and flattened (Jinja's binary, left-nested ``a and b and c`` becomes one node
with three args); ``x not in [...]`` becomes ``not (x in [...])``; a unary
minus on a number literal is folded into the constant; a tuple literal on the
right of ``in`` becomes a list. Filter arguments are child nodes (constants or
names); keyword arguments are ``Expr("kwarg", key, (value,))``.

``UnsupportedExpression.code`` says which TPL code the compiler reports:
TPL005 (call), TPL006 (unknown filter), TPL009 (arithmetic), TPL015 (other),
TPL016 (attribute of a non-loop name), TPL017 (``loop.*`` outside a loop),
TPL018 (attribute or item starting with ``_``: the sandbox refuses it) and
TPL020 (``is <test>``). ``data`` holds the registry format keys.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from coquill_engine.schema.compiled import ExprRef

#: ``loop.<attr>`` built-ins accepted inside a loop (never fields).
LOOP_ATTRS = frozenset(
    {"index", "index0", "first", "last", "length", "revindex", "revindex0"}
)

_CMP_JINJA = {"eq": "==", "ne": "!=", "lt": "<", "lteq": "<=", "gt": ">", "gteq": ">="}
_ARITH_JINJA = {"Add": "+", "Sub": "-", "Mul": "*", "Div": "/"}
_OTHER_ARITH = {"FloorDiv": "//", "Mod": "%", "Pow": "**", "Neg": "-", "Pos": "+"}


class UnsupportedExpression(Exception):
    """``construct`` names what was found (e.g. "a function call")."""

    def __init__(
        self,
        construct: str,
        src: str,
        *,
        code: str = "TPL015",
        data: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(f"{construct}: {src}")
        self.construct = construct
        self.src = src
        self.code = code
        self.data = dict(data or {})


@dataclass(frozen=True)
class Expr:
    """One node. ``op``: name | attr | const | list | cmp | in | not | and | or |
    filter | loop | arith | kwarg. ``args`` are child nodes; ``value`` holds the
    name, attribute path, constant, operator or filter name; ``fargs`` filter
    arguments (child nodes)."""

    op: str
    value: Any = None
    args: tuple["Expr", ...] = ()
    fargs: tuple[Any, ...] = ()


# --------------------------------------------------------------------------
# Jinja -> Expr


def _dotted(node: Any) -> str:
    """Best-effort dotted spelling of a callee or attribute chain."""
    from jinja2 import nodes

    if isinstance(node, nodes.Name):
        return node.name
    if isinstance(node, nodes.Getattr):
        return f"{_dotted(node.node)}.{node.attr}"
    if isinstance(node, nodes.Getitem):
        return f"{_dotted(node.node)}[...]"
    return node.__class__.__name__.lower()


def _private_access(node: Any) -> str | None:
    """First ``_``-prefixed attribute or item read anywhere in ``node``."""
    from jinja2 import nodes

    for sub in [node, *node.find_all((nodes.Getattr, nodes.Getitem))]:
        if isinstance(sub, nodes.Getattr) and sub.attr.startswith("_"):
            return f"{_dotted(sub.node)}.{sub.attr}"
        if (
            isinstance(sub, nodes.Getitem)
            and isinstance(sub.arg, nodes.Const)
            and isinstance(sub.arg.value, str)
            and sub.arg.value.startswith("_")
        ):
            return f"{_dotted(sub.node)}[{sub.arg.value!r}]"
    return None


#: Names that cannot be fields (TPL023), found by probing the sandboxed
#: environment: render ``{{ name }}`` (and ``{% if name %}``) with an answer
#: under that name and see whether the answer prints. ``self`` is the only one
#: that does not (Jinja binds it to the template); Jinja's globals (``range``,
#: ``cycler``...) and ``super``/``caller``/``varargs``/``kwargs`` are shadowed
#: by the context and print. ``loop`` is TPL017's; ``true``/``none`` are
#: literals, never names. ``tests/unit/expr/test_expr_model.py`` re-probes.
RESERVED_NAMES = frozenset({"self"})


def reserved_names() -> frozenset[str]:
    """Names that cannot be fields (TPL023); see :data:`RESERVED_NAMES`."""
    return RESERVED_NAMES


def _private_item_attr(node: Any, loop_vars: frozenset[str]) -> str | None:
    """``item._x`` on a loop variable: a reserved item attribute (TPL023)."""
    from jinja2 import nodes

    for sub in [node, *node.find_all(nodes.Getattr)]:
        if (
            isinstance(sub, nodes.Getattr)
            and isinstance(sub.node, nodes.Name)
            and sub.node.name in loop_vars
            and sub.attr.startswith("_")
        ):
            return f"{sub.node.name}.{sub.attr}"
    return None


def _first_call(node: Any) -> Any:
    from jinja2 import nodes

    if isinstance(node, nodes.Call):
        return node
    return next(iter(node.find_all(nodes.Call)), None)


def from_jinja(
    node: Any, *, loop_vars: frozenset[str] = frozenset(), allow_arith: bool = False
) -> Expr:
    """Convert a ``jinja2.nodes.Expr`` (vendored Jinja2) to :class:`Expr`.

    Raises :class:`UnsupportedExpression`. Security- and call-related refusals
    are checked over the whole expression first, so ``f(x.y)`` is reported as
    a call and ``a.__class__`` as a sandbox refusal, whatever else it holds."""
    src = _src_hint(node)
    item_private = _private_item_attr(node, loop_vars)
    if item_private is not None:
        raise UnsupportedExpression(
            "a reserved item attribute",
            src,
            code="TPL023",
            data={"name": item_private, "expr": item_private},
        )
    private = _private_access(node)
    if private is not None:
        raise UnsupportedExpression(
            "access to a Python internal",
            src,
            code="TPL018",
            data={"expr": private, "detail": "names starting with _ are internals"},
        )
    call = _first_call(node)
    if call is not None:
        name = _dotted(call.node)
        raise UnsupportedExpression(
            "a function call", src, code="TPL005", data={"name": name}
        )
    return _conv(node, loop_vars, allow_arith, src)


def _src_hint(node: Any) -> str:
    """A readable rendition of any Jinja expression node, for messages only
    (not canonical; unknown nodes print as their class name)."""
    from jinja2 import nodes

    h = _src_hint
    if isinstance(node, nodes.Name):
        return node.name
    if isinstance(node, nodes.Const):
        return _const_src(node.value) if not isinstance(node.value, (bytes,)) else "?"
    if isinstance(node, nodes.Getattr):
        return f"{h(node.node)}.{node.attr}"
    if isinstance(node, nodes.Getitem):
        return f"{h(node.node)}[{h(node.arg)}]"
    if isinstance(node, (nodes.List, nodes.Tuple)):
        return "[" + ", ".join(h(i) for i in node.items) + "]"
    if isinstance(node, nodes.Call):
        args = [h(a) for a in node.args] + [
            f"{k.key}={h(k.value)}" for k in node.kwargs
        ]
        return f"{h(node.node)}({', '.join(args)})"
    if isinstance(node, nodes.Filter):
        args = [h(a) for a in node.args] + [
            f"{k.key}={h(k.value)}" for k in node.kwargs
        ]
        base = h(node.node) if node.node is not None else ""
        return f"{base}|{node.name}" + (f"({', '.join(args)})" if args else "")
    if isinstance(node, nodes.Test):
        return f"{h(node.node)} is {node.name}"
    if isinstance(node, nodes.Concat):
        return " ~ ".join(h(n) for n in node.nodes)
    if isinstance(node, nodes.CondExpr):
        tail = f" else {h(node.expr2)}" if node.expr2 is not None else ""
        return f"{h(node.expr1)} if {h(node.test)}{tail}"
    if isinstance(node, nodes.BinExpr):
        return f"{h(node.left)} {node.operator} {h(node.right)}"
    if isinstance(node, nodes.UnaryExpr):
        return f"{node.operator} {h(node.node)}".replace("- ", "-")
    if isinstance(node, nodes.Compare):
        ops = {**_CMP_JINJA, "in": "in", "notin": "not in"}
        rest = " ".join(f"{ops.get(o.op, o.op)} {h(o.expr)}" for o in node.ops)
        return f"{h(node.expr)} {rest}"
    if isinstance(node, nodes.Slice):
        return ":".join(h(x) if x is not None else "" for x in (node.start, node.stop))
    return node.__class__.__name__


def _conv(node: Any, loop_vars: frozenset[str], allow_arith: bool, src: str) -> Expr:
    from jinja2 import nodes

    def conv(n: Any) -> Expr:
        return _conv(n, loop_vars, allow_arith, src)

    def unsupported(construct: str, code: str = "TPL015", **data: Any) -> Any:
        data.setdefault("expr", src)
        data.setdefault("construct", construct)
        return UnsupportedExpression(construct, src, code=code, data=data)

    if isinstance(node, nodes.Name):
        if node.name == "loop" and "loop" not in loop_vars:
            if loop_vars:
                raise unsupported("`loop` on its own")
            raise unsupported("loop.* outside a loop", "TPL017")
        if node.name in loop_vars:
            raise unsupported(
                f"the loop variable `{node.name}` on its own (use `{node.name}.<attribute>`)"
            )
        if node.name in reserved_names():
            raise unsupported("a reserved name", "TPL023", name=node.name)
        return Expr("name", node.name)
    if isinstance(node, nodes.Getattr):
        base = node.node
        if isinstance(base, nodes.Name):
            if base.name == "loop":
                if not loop_vars:
                    raise unsupported(
                        "loop.* outside a loop", "TPL017", expr=f"loop.{node.attr}"
                    )
                if node.attr not in LOOP_ATTRS:
                    raise unsupported(f"`loop.{node.attr}`")
                return Expr("loop", node.attr)
            if base.name in loop_vars:
                return Expr("attr", f"{base.name}.{node.attr}")
            raise unsupported(
                "an attribute of a non-loop name",
                "TPL016",
                expr=f"{base.name}.{node.attr}",
                name=base.name,
                suggestion=f"{base.name}_{node.attr}",
            )
        raise unsupported("an attribute of an attribute")
    if isinstance(node, nodes.Const):
        v = node.value
        if v is None or isinstance(v, (str, bool, int, float)):
            return Expr("const", v)
        raise unsupported("a literal of an unsupported kind")
    if isinstance(node, (nodes.List, nodes.Tuple)):
        items = []
        for it in node.items:
            c = conv(it)
            if c.op != "const":
                raise unsupported("a list holding something other than literals")
            items.append(c)
        return Expr("list", None, tuple(items))
    if isinstance(node, nodes.Neg) and isinstance(node.node, nodes.Const):
        v = node.node.value
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return Expr("const", -v)
    if isinstance(node, nodes.Compare):
        if len(node.ops) != 1:
            raise unsupported("a chained comparison")
        op = node.ops[0]
        lhs = conv(node.expr)
        if op.op in ("in", "notin"):
            rhs_node = op.expr
            if not isinstance(rhs_node, (nodes.List, nodes.Tuple)):
                raise unsupported("`in` with something other than a list literal")
            e = Expr("in", None, (lhs, conv(rhs_node)))
            return Expr("not", None, (e,)) if op.op == "notin" else e
        if op.op not in _CMP_JINJA:
            raise unsupported(f"the operator `{op.op}`")
        rhs = conv(op.expr)
        if rhs.op == "list" or lhs.op == "list":
            raise unsupported("a list outside `in`")
        return Expr("cmp", _CMP_JINJA[op.op], (lhs, rhs))
    if isinstance(node, (nodes.And, nodes.Or)):
        op = "and" if isinstance(node, nodes.And) else "or"
        parts: list[Expr] = []
        for side in (node.left, node.right):
            c = conv(side)
            parts.extend(c.args if c.op == op else (c,))
        return Expr(op, None, tuple(parts))
    if isinstance(node, nodes.Not):
        return Expr("not", None, (conv(node.node),))
    if isinstance(node, nodes.Filter):
        from coquill_engine.values.filters import FILTERS

        if node.name not in FILTERS:
            raise unsupported(
                "an unknown filter",
                "TPL006",
                name=node.name,
                allowed=", ".join(sorted(FILTERS)),
            )
        if node.dyn_args is not None or node.dyn_kwargs is not None:
            raise unsupported("*args or **kwargs in a filter")
        if node.node is None:
            raise unsupported("a filter block")
        fargs: list[Expr] = []
        for a in node.args:
            c = conv(a)
            if c.op not in ("const", "name", "attr", "loop"):
                raise unsupported("a filter argument that is not a literal or a name")
            fargs.append(c)
        for kw in node.kwargs:
            c = conv(kw.value)
            if c.op not in ("const", "name", "attr", "loop"):
                raise unsupported("a filter argument that is not a literal or a name")
            fargs.append(Expr("kwarg", kw.key, (c,)))
        return Expr("filter", node.name, (conv(node.node),), tuple(fargs))
    if isinstance(node, nodes.Test):
        name = _dotted(node.node) if isinstance(node.node, nodes.Name) else "x"
        raise unsupported("a Jinja test", "TPL020", test=node.name, name=name)
    if isinstance(node, nodes.BinExpr) or isinstance(node, (nodes.Neg, nodes.Pos)):
        kind = node.__class__.__name__
        sym = _ARITH_JINJA.get(kind) or _OTHER_ARITH.get(kind, kind)
        if allow_arith and kind in _ARITH_JINJA:
            return Expr("arith", sym, (conv(node.left), conv(node.right)))
        if allow_arith:
            raise unsupported(f"the operator `{sym}`")
        raise unsupported(f"arithmetic (`{sym}`)", "TPL009", op=sym)
    if isinstance(node, nodes.Concat):
        raise unsupported("string concatenation (`~`)")
    if isinstance(node, nodes.CondExpr):
        raise unsupported("a conditional expression (`x if y else z`)")
    if isinstance(node, (nodes.Getitem, nodes.Slice)):
        raise unsupported("a subscript (`x[...]`)")
    if isinstance(node, nodes.Dict):
        raise unsupported("a dict literal")
    if isinstance(node, nodes.Call):  # pragma: no cover - caught in from_jinja
        raise unsupported("a function call", "TPL005", name=_dotted(node.node))
    raise unsupported(f"`{node.__class__.__name__}`")


def parse(
    src: str, *, loop_vars: frozenset[str] = frozenset(), allow_arith: bool = False
) -> Expr:
    """Parse an expression string (overlay rules, computed values, naming) with
    the shared environment's parser, then :func:`from_jinja`.

    A syntax error raises :class:`UnsupportedExpression` with code TPL001."""
    from jinja2 import TemplateSyntaxError
    from jinja2.parser import Parser

    from coquill_engine.expr.environment import make_environment

    env = make_environment(purpose="compile")
    try:
        parser = Parser(env, src, state="variable")
        node = parser.parse_expression()
        if not parser.stream.current.test("eof"):
            raise TemplateSyntaxError(
                "unexpected text after the expression", parser.stream.current.lineno
            )
    except TemplateSyntaxError as exc:
        raise UnsupportedExpression(
            "a syntax error", src, code="TPL001", data={"detail": exc.message}
        ) from None
    return from_jinja(node, loop_vars=loop_vars, allow_arith=allow_arith)


# --------------------------------------------------------------------------
# Printing


def _quote(s: str) -> str:
    return "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _const_src(v: Any) -> str:
    if v is None:
        return "none"
    if v is True:
        return "true"
    if v is False:
        return "false"
    if isinstance(v, str):
        return _quote(v)
    return repr(v)


_ATOMS = ("name", "attr", "const", "loop", "filter", "list")


def to_source(e: Expr) -> str:
    """Canonical Jinja source: single-quoted strings, single spaces around
    operators, explicit parentheses for every and/or under not or another
    operator. ``parse(to_source(e)) == e`` for every supported e."""
    op = e.op
    if op in ("name", "attr"):
        return e.value
    if op == "loop":
        return f"loop.{e.value}"
    if op == "const":
        return _const_src(e.value)
    if op == "list":
        return "[" + ", ".join(to_source(a) for a in e.args) + "]"
    if op == "kwarg":
        return f"{e.value}={to_source(e.args[0])}"
    if op == "filter":
        inner = e.args[0]
        base = to_source(inner)
        if inner.op not in _ATOMS:
            base = f"({base})"
        if e.fargs:
            return f"{base}|{e.value}(" + ", ".join(to_source(a) for a in e.fargs) + ")"
        return f"{base}|{e.value}"
    if op == "arith":
        return " ".join(
            [
                _operand(e.args[0], wrap=("arith",)),
                e.value,
                _operand(e.args[1], wrap=("arith",)),
            ]
        )
    if op == "cmp":
        return f"{_operand(e.args[0])} {e.value} {_operand(e.args[1])}"
    if op == "in":
        return f"{_operand(e.args[0])} in {to_source(e.args[1])}"
    if op == "not":
        a = e.args[0]
        inner = to_source(a)
        if a.op in ("and", "or", "not"):
            inner = f"({inner})"
        return f"not {inner}"
    if op in ("and", "or"):
        parts = []
        for a in e.args:
            s = to_source(a)
            parts.append(f"({s})" if a.op in ("and", "or", "not") else s)
        return f" {op} ".join(parts)
    raise ValueError(f"cannot print node {op!r}")


def _operand(e: Expr, *, wrap: tuple[str, ...] = ()) -> str:
    s = to_source(e)
    if e.op in ("and", "or", "not", "cmp", "in") or e.op in wrap:
        return f"({s})"
    return s


# --------------------------------------------------------------------------
# Analysis


def names(e: Expr) -> list[str]:
    """Dotted value paths read, in first-occurrence order, without loop.*."""
    out: list[str] = []

    def walk(n: Expr) -> None:
        if n.op in ("name", "attr"):
            if n.value not in out:
                out.append(n.value)
            return
        for a in n.args:
            walk(a)
        for a in n.fargs:
            if isinstance(a, Expr):
                walk(a)

    walk(e)
    return out


def ref(e: Expr) -> ExprRef:
    """``ExprRef(to_source(e), names(e))``."""
    return ExprRef(src=to_source(e), names=names(e))


def _join(op: str, parts: list[Expr]) -> Expr | None:
    flat: list[Expr] = []
    for p in parts:
        for q in p.args if p.op == op else (p,):
            if q not in flat:
                flat.append(q)
    if not flat:
        return None
    if len(flat) == 1:
        return flat[0]
    return Expr(op, None, tuple(flat))


def conj(parts: list[Expr]) -> Expr | None:
    """AND of parts (None when empty); flattens nested ands. A None part means
    "always true" and is dropped; duplicates are dropped."""
    return _join("and", [p for p in parts if p is not None])


def disj(parts: list[Expr]) -> Expr | None:
    """OR of parts (None when empty, or when any part is None = always)."""
    if not parts or any(p is None for p in parts):
        return None
    return _join("or", parts)


def negate(e: Expr) -> Expr:
    if e.op == "not":
        return e.args[0]
    return Expr("not", None, (e,))


def rename_loop_var(e: Expr, old: str, new: str) -> Expr:
    """Rewrite ``old.attr`` to ``new.attr`` (two loops over one list may use
    different loop variable names; the compiler keeps the first)."""
    if e.op == "attr" and e.value.split(".", 1)[0] == old:
        return Expr("attr", new + "." + e.value.split(".", 1)[1])
    if not e.args and not e.fargs:
        return e
    return Expr(
        e.op,
        e.value,
        tuple(rename_loop_var(a, old, new) for a in e.args),
        tuple(
            rename_loop_var(a, old, new) if isinstance(a, Expr) else a for a in e.fargs
        ),
    )


_DESCRIBE_CMP = {
    "==": "is",
    "!=": "is not",
    "<": "is less than",
    "<=": "is at most",
    ">": "is more than",
    ">=": "is at least",
}


def describe(e: Expr, labels: dict[str, str]) -> str:
    """Plain words for ``explain``: ``Seat is "icc" and Emergency arbitrator is yes``."""

    def label(n: Expr) -> str:
        if n.op in ("name", "attr"):
            if n.value in labels:
                return labels[n.value]
            last = n.value.rsplit(".", 1)[-1].replace("_", " ")
            return last[:1].upper() + last[1:]
        if n.op == "const":
            if isinstance(n.value, str):
                return f'"{n.value}"'
            if n.value is True:
                return "yes"
            if n.value is False:
                return "no"
            return "nothing" if n.value is None else str(n.value)
        if n.op == "loop":
            return f"the item's {n.value.replace('0', ' (from 0)')}"
        if n.op == "filter":
            return f"{label(n.args[0])} ({n.value})"
        if n.op == "arith":
            return f"{label(n.args[0])} {n.value} {label(n.args[1])}"
        return words(n)

    def words(n: Expr) -> str:
        if n.op in ("name", "attr", "filter", "loop"):
            return f"{label(n)} is yes"
        if n.op == "const":
            return label(n)
        if n.op == "cmp":
            return f"{label(n.args[0])} {_DESCRIBE_CMP[n.value]} {label(n.args[1])}"
        if n.op == "in":
            opts = ", ".join(label(a) for a in n.args[1].args)
            return f"{label(n.args[0])} is one of {opts}"
        if n.op == "not":
            a = n.args[0]
            if a.op in ("name", "attr", "filter", "loop"):
                return f"{label(a)} is no"
            if a.op == "in":
                opts = ", ".join(label(x) for x in a.args[1].args)
                return f"{label(a.args[0])} is not one of {opts}"
            if a.op == "cmp" and a.value in ("==", "!="):
                flip = "is not" if a.value == "==" else "is"
                return f"{label(a.args[0])} {flip} {label(a.args[1])}"
            return f"not ({words(a)})"
        if n.op in ("and", "or"):
            return f" {n.op} ".join(
                f"({words(a)})" if a.op in ("and", "or") else words(a) for a in n.args
            )
        return to_source(n)

    return words(e)


@dataclass
class ChoiceTests:
    """Literals a field is compared with, gathered by the compiler."""

    field: str
    values: set[str] = field(default_factory=set)
