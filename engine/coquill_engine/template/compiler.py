"""Template -> CompiledTemplate (ENG-1, ENG-2). Owner: WP-A2.

Depends on ``schema.reader.TemplateSource`` only; obtains it from
``word.adapter.read_template`` (or the ENG-16 reader) via
``word.reader_for()``. Walks each part's Jinja AST (vendored Jinja2, parsed
by ``expr.environment``), builds fields, tree, reachability and findings,
merges the overlay (``template.overlay.merge``) and runs naming lint.

Choices of contract reading (see DESIGN §4.3):

* Only rendered parts give fields; each part (and each document property) is
  parsed on its own, as docxtpl renders them. A syntax error (TPL001) loses
  that part only.
* A top-level field used inside a loop gets the conditions enclosing the loop
  plus the in-loop conditions that do not read the loop variable (an
  over-approximation: such a field may be asked when no item needs it, never
  the reverse).
* TPL013/TPL014 and the automatic ``other`` choice are computed here, after
  ``overlay.merge`` (agreed with WP-B).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from coquill_engine.schema.common import FieldType, SourceLocation, Story
from coquill_engine.schema.compiled import (
    Branch,
    ChoiceSpec,
    CompiledTemplate,
    FieldSpec,
    GroupSpec,
    Occurrence,
    OverlayInfo,
    TemplateInfo,
    TreeNode,
)
from coquill_engine.schema.lint import Finding
from coquill_engine.schema.overlay import Overlay
from coquill_engine.schema.reader import RENDERED_PROPERTIES, TemplateSource
from coquill_engine.template.pack import Pack

_STORY_RANK = {
    Story.BODY: 0,
    Story.HEADER: 1,
    Story.FOOTER: 2,
    Story.FOOTNOTES: 3,
    Story.DOCPROPS: 4,
}
_RAW_TAG = re.compile(r"\{%-?(?:(p|tr|tc|r)(?=\s))?")
_ANY_TAG = re.compile(r"\{%.*?%\}|\{\{.*?\}\}|\{#.*?#\}", re.S)
_XML_TAG = re.compile(r"<[^>]*>")
#: docxtpl tag forms outside DESIGN §5.1 (TPL024): {{p/{{tr/{{tc/{{r,
#: {%r, {#p/{#tr/{#tc and the table helpers cellbg, colspan, hm, vm.
_DOCXTPL_ONLY = re.compile(
    r"\{\{-?(?:p|tr|tc|r)\s.*?\}\}"
    r"|\{%-?r\s.*?%\}"
    r"|\{#(?:p|tr|tc)\s.*?#\}"
    r"|\{%-?\s*(?:cellbg|colspan|hm|vm)\b.*?%\}",
    re.S,
)
_HEADING = re.compile(r"^(Heading|Title)", re.I)
MAX_DEPTH = 3


def compile_pack(
    pack: Pack, *, cache_dirs: list[Path] | None = None, allow_errors: bool = False
) -> CompiledTemplate:
    """Cached compile. Computes the cache key (``template.cache.cache_key``),
    returns the cached file when valid, else reads, compiles and stores.
    Raises LintErrors when any finding is an error and ``allow_errors`` is
    False; DriftConflict for OVL004; DependencyMissing when the cache misses
    and no reader is available.

    ``cache_dirs`` are the fallbacks after ``<pack>/.coquill/compiled.json``:
    an entry ending in ``.json`` is a file; a directory named ``cache`` (the
    ``<root>/.coquill/cache`` fallback) holds ``<key>.json``; any other
    directory (a job folder) holds ``compiled.json``."""
    from coquill_engine import util
    from coquill_engine.errors import DriftConflict, LintErrors
    from coquill_engine.template import cache
    from coquill_engine.template import overlay as overlay_mod

    template_sha = util.sha256_file(pack.template)
    overlay_sha = util.sha256_file(pack.overlay) if pack.overlay else None
    key = cache.cache_key(template_sha, overlay_sha)
    locations = _cache_locations(pack, key, cache_dirs or [])
    if not allow_errors:
        hit = cache.read_cache(key, locations)
        if hit is not None:
            return hit

    overlay: Overlay | None = None
    overlay_findings: list[Finding] = []
    if pack.overlay:
        overlay, overlay_findings = overlay_mod.load_overlay(pack.overlay)

    from coquill_engine import word

    source = word.reader_for()(pack.template)
    compiled = compile_source(
        source, overlay, pack_name=pack.name, overlay_sha256=overlay_sha
    )
    compiled.findings[:0] = overlay_findings
    compiled.template.file = pack.template.name
    compiled.template.sha256 = template_sha
    compiled.cache_key = key
    try:
        compiled.template.size = pack.template.stat().st_size
    except OSError:
        pass
    if compiled.overlay.file is not None and pack.overlay is not None:
        compiled.overlay.file = pack.overlay.name
    compiled.compiled_at = util.utc_now_iso()

    errors = [f for f in compiled.findings if f.severity.value == "error"]
    if errors:
        if allow_errors:
            return compiled
        summary = "; ".join(f"{f.code} {f.message}" for f in errors[:5])
        if any(f.code == "OVL004" for f in errors):
            raise DriftConflict(
                f"{pack.name}: the overlay and the template disagree: {summary}",
                details={"findings": errors, "pack": pack.name},
            )
        raise LintErrors(
            f"{pack.name}: {len(errors)} template error(s): {summary}",
            details={"findings": errors, "pack": pack.name},
        )
    if allow_errors:
        return compiled
    cache.write_cache(compiled, locations if pack.writable else locations[1:])
    return compiled


def _cache_locations(pack: Pack, key: str, cache_dirs: list[Path]) -> list[Path]:
    locs = [pack.dir / ".coquill" / "compiled.json"]
    for d in cache_dirs:
        d = Path(d)
        if d.suffix == ".json":
            locs.append(d)
        elif d.name == "cache":
            locs.append(d / f"{key}.json")
        else:
            locs.append(d / "compiled.json")
    return locs


# ---------------------------------------------------------------------------
# Derivation state


@dataclass
class _Usage:
    """Everything the walk learned about one field (or one item field)."""

    name: str
    printed: bool = False
    truth: bool = False
    filtered: bool = False  # used through a filter (|upper, |date...)
    list_join: bool = False  # |join on the bare name: a list
    list_length: bool = False  # |length on the bare name: a list unless text
    compared: bool = False  # in a comparison (==, !=, <, <=, >, >=, in)
    ordered_strs: list[str] = field(default_factory=list)  # x < '2026-01-01'
    equal_with: list[str] = field(default_factory=list)
    bool_lit: bool = False
    number: bool = False
    iterated: bool = False
    open_choice: bool = False
    filter_types: list[str] = field(default_factory=list)
    str_lits: dict[str, list[SourceLocation]] = field(default_factory=dict)
    ordered_with: list[str] = field(default_factory=list)
    occurrences: list[Occurrence] = field(default_factory=list)
    whens: list[Any] = field(default_factory=list)  # model.Expr | None
    first: SourceLocation | None = None
    loop_var: str | None = None
    items: dict[str, "_Usage"] = field(default_factory=dict)
    item_order: list[str] = field(default_factory=list)


@dataclass
class _Loop:
    var: str
    list_name: str
    base: int  # len(conds) at loop entry


@dataclass
class _Part:
    part: str
    story: Story
    facts: dict[int, Any]
    lines: list[str]
    line_tags: dict[int, list[str]] = field(default_factory=dict)
    seen_kw: dict[tuple[int, str], int] = field(default_factory=dict)


class _Compiler:
    def __init__(self, env: Any) -> None:
        self.env = env
        self.fields: dict[str, _Usage] = {}
        self.order: list[str] = []
        self.findings: list[Finding] = []
        self.tree: list[TreeNode] = []
        self.loop_vars: dict[str, SourceLocation] = {}
        self.headings: list[tuple[int, str]] = []
        self.first_body_para: dict[str, int] = {}
        self.tagged_properties: list[str] = []
        self._noted: set[tuple[str, str, int | None, str, str, str]] = set()
        self._pc: _Part | None = None

    # -- locations and findings ---------------------------------------------

    def loc(self, pc: _Part, lineno: int | None) -> SourceLocation:
        para = (lineno - 1) if lineno else None
        facts = pc.facts.get(para) if para is not None else None
        if facts is not None:
            excerpt = facts.raw_text
        elif para is not None and para < len(pc.lines):
            excerpt = _XML_TAG.sub("", pc.lines[para])
        else:
            excerpt = None
        if excerpt is not None:
            excerpt = excerpt.strip()
            if len(excerpt) > 120:
                excerpt = excerpt[:117] + "..."
        return SourceLocation(
            part=pc.part,
            story=pc.story,
            paragraph=para,
            path=getattr(facts, "path", None),
            excerpt=excerpt or None,
        )

    def find(self, code: str, loc: SourceLocation | None, subject=None, **data):
        key = (
            code,
            str(subject),
            loc.paragraph if loc else None,
            loc.part if loc else "",
            str(data.get("expr", "")),
            str(data.get("value", "")),
        )
        if key in self._noted:
            return
        self._noted.add(key)
        from coquill_engine.lint.registry import make

        self.findings.append(make(code, location=loc, subject=subject, **data))

    def unsupported(self, exc: Any, loc: SourceLocation) -> None:
        data = dict(exc.data)
        data.setdefault("expr", exc.src)
        data.setdefault("construct", exc.construct)
        subject = data.get("name") or data.get("expr")
        self.find(exc.code, loc, subject=subject, **data)

    # -- parts --------------------------------------------------------------

    def compile_part(self, part: Any) -> None:
        facts = {f.index: f for f in part.paragraphs}
        lines = part.text.split("\n")
        pc = _Part(part.part, part.story, facts, lines)
        self._pc = pc
        if part.story is Story.DOCPROPS:
            for i, line in enumerate(lines):
                f = facts.get(i)
                path = getattr(f, "path", None)
                if path not in RENDERED_PROPERTIES:
                    continue  # DOC020 is word.structure's
                if "{{" in line or "{%" in line:
                    self.tagged_properties.append(path)
                self.compile_text(pc, "\n" * i + line)
            return
        for i, f in sorted(facts.items()):
            for m in _DOCXTPL_ONLY.finditer(f.raw_text):
                self.find(
                    "TPL024", self.loc(pc, i + 1), subject=m.group(0), tag=m.group(0)
                )
        if part.story is Story.BODY:
            for i, f in sorted(facts.items()):
                if f.style and _HEADING.match(f.style) and f.raw_text.strip():
                    self.headings.append((i, f.raw_text.strip()))
        self.compile_text(pc, part.text)

    def compile_text(self, pc: _Part, text: str) -> None:
        from jinja2 import TemplateSyntaxError

        try:
            tokens = list(self.env.lex(text))
            tree = self.env.parse(text)
        except TemplateSyntaxError as exc:
            self.find(
                "TPL001",
                self.loc(pc, exc.lineno),
                subject=pc.part,
                detail=exc.message or str(exc),
            )
            return
        tags: dict[int, list[str]] = {}
        expect_kw = False
        for lineno, kind, value in tokens:
            if kind == "block_begin":
                expect_kw = True
                tags.setdefault(lineno, []).append("?")
                start_line = lineno
            elif expect_kw and kind == "name":
                tags[start_line][-1] = value
                expect_kw = False
            elif kind == "comment" and ("{{" in value or "{%" in value):
                self.find("TPL022", self.loc(pc, lineno), subject=pc.part)
        pc.line_tags = tags
        if pc.story is not Story.DOCPROPS:
            self._blank_line_notes(pc, tags)
        self.tree.extend(self.walk(pc, tree.body, [], None, 0))

    def _blank_line_notes(self, pc: _Part, tags: dict[int, list[str]]) -> None:
        for lineno in sorted(tags):
            f = pc.facts.get(lineno - 1)
            if f is None:
                continue
            raw = f.raw_text
            kinds = [m.group(1) for m in _RAW_TAG.finditer(raw)]
            if not kinds or any(kinds):
                continue
            if _ANY_TAG.sub("", raw).strip() or "{{" in raw:
                continue
            self.find("TPL021", self.loc(pc, lineno), subject=pc.part)

    def block_of(self, pc: _Part, lineno: int, kw: str) -> str:
        ordinal = pc.seen_kw.get((lineno, kw), 0)
        pc.seen_kw[(lineno, kw)] = ordinal + 1
        kws = pc.line_tags.get(lineno, [])
        positions = [i for i, k in enumerate(kws) if k == kw]
        if ordinal >= len(positions):
            return "inline"
        k = positions[ordinal]
        f = pc.facts.get(lineno - 1)
        if f is None:
            return "inline"
        if f.in_textbox and "{%" not in f.raw_text:
            # §4.2 limit (C1): a tag after an inline text box lands on the
            # text box's last line; its owner is the nearest earlier
            # paragraph outside the text box.
            j = f.index - 1
            while j >= 0 and pc.facts.get(j) is not None and pc.facts[j].in_textbox:
                j -= 1
            if pc.facts.get(j) is not None:
                f = pc.facts[j]
        kinds = [m.group(1) for m in _RAW_TAG.finditer(f.raw_text)]
        if not kinds and f.cell:
            # {%tr %}/{%tc %}: the marker sits on the row's first paragraph;
            # the tag may be in a later cell of the same row.
            row = f.cell.rsplit("/", 1)[0]
            for j in range(f.index + 1, f.index + 200):
                g = pc.facts.get(j)
                if g is None or not g.cell or not g.cell.startswith(row + "/"):
                    break
                kinds = [m.group(1) for m in _RAW_TAG.finditer(g.raw_text)]
                if kinds:
                    k = 0
                    break
        if k < len(kinds):
            return kinds[k] or "inline"
        return "inline"

    # -- walking ------------------------------------------------------------

    def walk(
        self,
        pc: _Part,
        body: list[Any],
        conds: list[Any],
        loop: _Loop | None,
        depth: int,
    ) -> list[TreeNode]:
        from jinja2 import nodes

        out: list[TreeNode] = []
        for node in body:
            loc = self.loc(pc, getattr(node, "lineno", None))
            if isinstance(node, nodes.Output):
                for child in node.nodes:
                    if isinstance(child, nodes.TemplateData):
                        continue
                    tn = self.output(pc, child, conds, loop, self.loc(pc, child.lineno))
                    if tn is not None:
                        out.append(tn)
            elif isinstance(node, nodes.If):
                out.append(self.if_node(pc, node, conds, loop, depth, loc))
            elif isinstance(node, nodes.For):
                tn = self.for_node(pc, node, conds, loop, depth, loc)
                if tn is not None:
                    out.append(tn)
            elif isinstance(node, (nodes.Assign, nodes.AssignBlock)):
                self.find("TPL002", loc, subject=pc.part)
            elif isinstance(node, (nodes.Macro, nodes.CallBlock)):
                self.find("TPL003", loc, subject=pc.part)
            elif isinstance(node, (nodes.Include, nodes.Import, nodes.FromImport)):
                tag = {
                    nodes.Include: "include",
                    nodes.Import: "import",
                    nodes.FromImport: "from ... import",
                }[type(node)]
                self.find("TPL004", loc, subject=pc.part, tag=tag)
            elif isinstance(node, nodes.Extends):
                self.find("TPL004", loc, subject=pc.part, tag="extends")
            else:
                kind = node.__class__.__name__
                label = {
                    "Block": "a {% block %} tag",
                    "FilterBlock": "a {% filter %} block",
                    "With": "a {% with %} block",
                    "Scope": "a scoped block",
                }.get(kind, f"a `{kind}` statement")
                self.find(
                    "TPL015", loc, subject=pc.part, expr=kind.lower(), construct=label
                )
        return out

    def _expr(self, pc, node, loop, loc, *, allow_loop=True):
        from coquill_engine.expr import model

        lv = frozenset([loop.var]) if loop and allow_loop else frozenset()
        try:
            return model.from_jinja(node, loop_vars=lv)
        except model.UnsupportedExpression as exc:
            self.unsupported(exc, loc)
            return None

    def output(self, pc, node, conds, loop, loc) -> TreeNode | None:
        from coquill_engine.expr import model

        e = self._expr(pc, node, loop, loc)
        if e is None:
            return None
        self.collect(e, "output", conds, loop, loc)
        filters: list[str] = []
        cur = e
        while cur.op == "filter":
            filters.insert(0, cur.value)
            cur = cur.args[0]
        return TreeNode(
            kind="out", location=loc, block="inline", expr=model.ref(e), filters=filters
        )

    def if_node(self, pc, node, conds, loop, depth, loc) -> TreeNode:
        from coquill_engine.expr import model

        if depth + 1 > MAX_DEPTH:
            self.find("TPL010", loc, subject=pc.part, depth=depth + 1)
        block = self.block_of(pc, node.lineno, "if")
        chain = [node, *node.elif_]
        tests: list[Any] = []
        branches: list[Branch] = []
        any_none = False
        for i, br in enumerate(chain):
            bloc = self.loc(pc, br.lineno) if i else loc
            if i:
                self.block_of(pc, br.lineno, "elif")
            t = self._expr(pc, br.test, loop, bloc)
            prior = [model.negate(x) for x in tests]
            if t is None:
                any_none = True
                eff = model.conj(prior)
                body = self.walk(
                    pc, br.body, conds + ([eff] if eff else []), loop, depth + 1
                )
                continue
            self.collect(t, "test", conds + prior, loop, bloc)
            eff = model.conj(prior + [t])
            body = self.walk(pc, br.body, conds + [eff], loop, depth + 1)
            branches.append(
                Branch(test=model.ref(t), effective=model.ref(eff), body=body)
            )
            tests.append(t)
        if node.else_:
            self.mark_open(tests, loop)
            eff = model.conj([model.negate(x) for x in tests])
            body = self.walk(
                pc,
                node.else_,
                conds + ([eff] if eff is not None else []),
                loop,
                depth + 1,
            )
            if not any_none and eff is not None:
                branches.append(Branch(test=None, effective=model.ref(eff), body=body))
        return TreeNode(kind="if", location=loc, block=block, branches=branches)

    def for_node(self, pc, node, conds, loop, depth, loc) -> TreeNode | None:
        from jinja2 import nodes

        from coquill_engine.expr import model

        block = self.block_of(pc, node.lineno, "for")
        it = node.iter
        is_items = (
            isinstance(it, nodes.Call)
            and isinstance(it.node, nodes.Getattr)
            and it.node.attr in ("items", "keys", "values")
        )
        if isinstance(node.target, nodes.Tuple) or is_items:
            targets = (
                ", ".join(getattr(n, "name", "?") for n in node.target.items)
                if isinstance(node.target, nodes.Tuple)
                else getattr(node.target, "name", "?")
            )
            lst = getattr(getattr(it, "node", None), "node", None)
            self.find(
                "TPL007",
                loc,
                subject=getattr(lst, "name", None),
                targets=targets,
                list=getattr(lst, "name", "items"),
            )
            return None
        iter_name = it.name if isinstance(it, nodes.Name) else None
        if node.else_:
            self.find("TPL008", loc, subject=iter_name, list=iter_name or "items")
        if loop is not None:
            self.find("TPL011", loc, subject=loop.list_name, outer=loop.list_name)
            return None
        if node.test is not None or node.recursive:
            what = (
                "a loop filter (`for ... if ...`)" if node.test else "a recursive loop"
            )
            self.find(
                "TPL015",
                loc,
                subject=iter_name,
                expr=f"for ... in {iter_name}",
                construct=what,
            )
            return None
        if iter_name is None:
            e = self._expr(pc, it, None, loc)
            if e is not None:
                self.find(
                    "TPL015",
                    loc,
                    expr=model.to_source(e),
                    construct="a loop over something other than a list field",
                )
            return None
        if iter_name == "loop":
            self.find("TPL017", loc, expr="loop")
            return None
        var = node.target.name
        from coquill_engine.expr.model import reserved_names

        for reserved in (var, iter_name):
            if reserved in reserved_names():
                self.find("TPL023", loc, subject=reserved, name=reserved)
                return None
        self.loop_vars.setdefault(var, loc)
        u = self.usage(iter_name, loc, pc)
        u.iterated = True
        if u.loop_var is None:
            u.loop_var = var
        when = self.top_when(conds, loop)
        u.occurrences.append(
            Occurrence(
                kind="iterate", location=loc, when=model.ref(when) if when else None
            )
        )
        u.whens.append(when)
        inner = _Loop(var=var, list_name=iter_name, base=len(conds))
        body = self.walk(pc, node.body, conds, inner, depth)
        return TreeNode(
            kind="for", location=loc, block=block, target=var, iter=iter_name, body=body
        )

    # -- usage collection ---------------------------------------------------

    def usage(self, name: str, loc: SourceLocation, pc: _Part) -> _Usage:
        u = self.fields.get(name)
        if u is None:
            u = _Usage(name=name, first=loc)
            self.fields[name] = u
            self.order.append(name)
            if pc.story is Story.BODY and loc.paragraph is not None:
                self.first_body_para[name] = loc.paragraph
        return u

    def item_usage(self, list_name: str, attr: str, loc: SourceLocation) -> _Usage:
        lu = self.fields[list_name]
        u = lu.items.get(attr)
        if u is None:
            u = _Usage(name=attr, first=loc)
            lu.items[attr] = u
            lu.item_order.append(attr)
        return u

    def top_when(self, conds: list[Any], loop: _Loop | None) -> Any:
        from coquill_engine.expr import model

        c = model.conj(list(conds))
        if c is None or loop is None:
            return c
        parts = c.args if c.op == "and" else (c,)
        keep = [p for p in parts if not _reads_loop(p, loop.var)]
        return model.conj(keep)

    def item_when(self, conds: list[Any], loop: _Loop) -> Any:
        from coquill_engine.expr import model

        lu = self.fields[loop.list_name]
        c = model.conj(list(conds[loop.base :]))
        if c is not None and lu.loop_var and lu.loop_var != loop.var:
            c = model.rename_loop_var(c, loop.var, lu.loop_var)
        return c

    def target(self, ref_node: Any, loop: _Loop | None, loc):
        """(usage, is_item) for a name/attr node, or (None, False)."""
        if ref_node.op == "name":
            return self.usage(ref_node.value, loc, self._pc), False
        if ref_node.op == "attr" and loop is not None:
            attr = ref_node.value.split(".", 1)[1]
            return self.item_usage(loop.list_name, attr, loc), True
        return None, False

    def collect(self, e: Any, kind: str, conds, loop, loc) -> None:
        from coquill_engine.expr import model

        def occ(n: Any, okind: str, filters: list[str] | None = None) -> _Usage | None:
            u, is_item = self.target(n, loop, loc)
            if u is None:
                return None
            if is_item:
                when = self.item_when(conds, loop)
            else:
                when = self.top_when(conds, loop)
            u.occurrences.append(
                Occurrence(
                    kind=okind,
                    location=loc,
                    when=model.ref(when) if when is not None else None,
                    filters=list(filters or []),
                )
            )
            u.whens.append(when)
            return u

        def base_of(n: Any) -> tuple[Any, list[str], list[Any]]:
            filters: list[str] = []
            args: list[Any] = []
            while n.op == "filter":
                filters.insert(0, n.value)
                args.extend(n.fargs)
                n = n.args[0]
            return n, filters, args

        def side(n: Any, okind: str, *, printed: bool, truth: bool) -> _Usage | None:
            """A value position. Returns the usage when ``n`` is a bare field."""
            from coquill_engine.values.filters import TYPE_FILTERS

            b, filters, fargs = base_of(n)
            for a in fargs:
                a = a.args[0] if a.op == "kwarg" else a
                if a.op in ("name", "attr"):
                    u = occ(a, "filter_arg")
                    if u is not None:
                        u.printed = True
            if b.op not in ("name", "attr"):
                if b.op not in ("const", "loop"):
                    walk(b)
                return None
            u = occ(b, okind, filters)
            if u is None:
                return None
            if b.op == "name" and "length" in filters:
                u.list_length = True
            if b.op == "name" and "join" in filters:
                u.list_join = True
                attr = _join_attribute(n)
                if attr is None:
                    # items are records (DESIGN §5.2): join needs an item field
                    from coquill_engine.expr import model as _m

                    self.find(
                        "TPL015",
                        loc,
                        subject=b.value,
                        expr=_m.to_source(n),
                        construct=(
                            "`join` without the name of an item field "
                            "(write `join(', ', attribute='name')`)"
                        ),
                    )
                if attr is not None:
                    item = self.item_usage(b.value, attr, loc)
                    item.printed = True
                    item.occurrences.append(
                        Occurrence(kind="output", location=loc, filters=["join"])
                    )
                    item.whens.append(None)
            for f in filters:
                if f in TYPE_FILTERS:
                    u.filter_types.append(TYPE_FILTERS[f])
            if filters:
                u.filtered = True
                return None
            u.printed |= printed
            u.truth |= truth
            return u

        def compare(op: str, lhs: Any, rhs: Any) -> None:
            lu = side(lhs, kind, printed=False, truth=False)
            ru = side(rhs, kind, printed=False, truth=False)
            for u, other in ((lu, rhs), (ru, lhs)):
                if u is None or other.op != "const":
                    continue
                v = other.value
                if isinstance(v, bool):
                    u.bool_lit = True
                elif isinstance(v, str):
                    if op in ("==", "!="):
                        u.str_lits.setdefault(v, []).append(loc)
                        if op == "!=":
                            u.open_choice = True
                    else:
                        # ordered against a string: a date (or a lint error),
                        # never a choice
                        u.ordered_strs.append(v)
                elif isinstance(v, (int, float)):
                    u.number = True
            for u in (lu, ru):
                if u is not None:
                    u.compared = True
            if lu is not None and ru is not None and op in ("<", "<=", ">", ">="):
                lu.ordered_with.append(ru.name)
                ru.ordered_with.append(lu.name)
            elif lu is not None and ru is not None:
                lu.equal_with.append(ru.name)
                ru.equal_with.append(lu.name)

        def walk(n: Any, negated: bool = False) -> None:
            if n.op in ("and", "or"):
                for a in n.args:
                    walk(a)
            elif n.op == "not":
                walk(n.args[0], negated=True)
            elif n.op == "cmp":
                compare(n.value, n.args[0], n.args[1])
            elif n.op == "in":
                u = side(n.args[0], kind, printed=False, truth=False)
                if u is not None:
                    u.compared = True
                    for c in n.args[1].args:
                        v = c.value
                        if isinstance(v, bool):
                            u.bool_lit = True
                        elif isinstance(v, str):
                            u.str_lits.setdefault(v, []).append(loc)
                        elif isinstance(v, (int, float)):
                            u.number = True
                    if negated:
                        u.open_choice = True
            elif n.op in ("name", "attr", "filter"):
                side(n, kind, printed=(kind == "output"), truth=(kind == "test"))
            elif n.op == "arith":
                for a in n.args:
                    side(a, kind, printed=False, truth=False)

        walk(e)

    def mark_open(self, tests: list[Any], loop: _Loop | None) -> None:
        """An ``else`` after tests comparing a field with text opens its choice."""
        for t in tests:
            for sub in _subexprs(t):
                if sub.op not in ("cmp", "in"):
                    continue
                lhs = sub.args[0]
                if sub.op == "cmp":
                    a, b = sub.args
                    lhs = a if b.op == "const" else b
                    other = b if b.op == "const" else a
                    if other.op != "const" or not isinstance(other.value, str):
                        continue
                if lhs.op == "name" and lhs.value in self.fields:
                    self.fields[lhs.value].open_choice = True
                elif lhs.op == "attr" and loop is not None:
                    attr = lhs.value.split(".", 1)[1]
                    lu = self.fields.get(loop.list_name)
                    if lu and attr in lu.items:
                        lu.items[attr].open_choice = True


def _join_attribute(n: Any) -> str | None:
    """The ``attribute`` argument of a ``join`` in a filter chain (third
    positional argument or ``attribute=``), when it is a string literal."""
    while n.op == "filter":
        if n.value == "join":
            pos = [a for a in n.fargs if a.op != "kwarg"]
            kws = {a.value: a.args[0] for a in n.fargs if a.op == "kwarg"}
            cand = kws.get("attribute", pos[2] if len(pos) > 2 else None)
            if cand is not None and cand.op == "const" and isinstance(cand.value, str):
                return cand.value
        n = n.args[0]
    return None


def _subexprs(e: Any):
    yield e
    for a in e.args:
        yield from _subexprs(a)


def _reads_loop(e: Any, var: str) -> bool:
    if e.op == "loop":
        return True
    if e.op == "attr" and e.value.split(".", 1)[0] == var:
        return True
    return any(_reads_loop(a, var) for a in e.args) or any(
        _reads_loop(a, var) for a in e.fargs if hasattr(a, "op")
    )


# ---------------------------------------------------------------------------
# Fields from usages


def _label(name: str) -> str:
    s = name.replace("_", " ").strip()
    return s[:1].upper() + s[1:]


def _ask(label: str, ftype: FieldType) -> str:
    if ftype is FieldType.BOOLEAN:
        return f"{label}?"
    if ftype is FieldType.LIST:
        return f"Add a {label.lower()}?"
    return f"What is the {label.lower()}?"


_EVIDENCE_WORDS = {
    "list": "a list (looped over)",
    "printed": "printed text",
    "choice": "a choice (compared with text)",
    "number": "a number",
    "date": "a date",
    "money": "money",
    "boolean": "a yes/no value",
}


def _resolve(
    u: _Usage, declared: FieldType | None = None
) -> tuple[FieldType, str, tuple[str, str] | None]:
    """(type, type_source, conflict) from one usage record. ``declared`` is
    the overlay's type, used only to keep ``|length`` on a text field."""
    from coquill_engine.values.types import BOOLEAN_PREFIXES, SUFFIX_TYPES

    strong: list[str] = []
    if u.str_lits:
        strong.append("choice")
    if u.number:
        strong.append("number")
    for t in u.filter_types:
        if t not in strong:
            strong.append(t)
    if u.bool_lit:
        strong.append("boolean")
    if u.ordered_strs and all(_iso_date(v) for v in u.ordered_strs):
        if "date" not in strong:
            strong.append("date")
    # |length implies a list only when nothing says the name is text
    length_list = (
        u.list_length
        and not u.printed
        and not strong
        and declared in (None, FieldType.LIST)
    )
    if u.iterated or u.list_join or length_list:
        others = strong + (["printed"] if u.printed else [])
        if others:
            return FieldType.LIST, "template", ("list", others[0])
        return FieldType.LIST, "template", None
    if "money" in strong and "number" in strong:
        strong.remove("number")
    if len(strong) > 1:
        return FieldType(strong[0]), "template", (strong[0], strong[1])
    if strong:
        return FieldType(strong[0]), "template", None
    if u.truth and not (u.printed or u.filtered):
        return FieldType.BOOLEAN, "template", None
    # a boolean prefix wins even when the field is also printed (Yes/No)
    if u.name.startswith(BOOLEAN_PREFIXES):
        return FieldType.BOOLEAN, ("template" if u.truth else "name_suffix"), None
    for suffix, ftype in SUFFIX_TYPES:
        if u.name.endswith(suffix):
            return ftype, "name_suffix", None
    return FieldType.TEXT, "default", None


def _iso_date(v: str) -> bool:
    import datetime as _dt

    try:
        _dt.date.fromisoformat(v)
    except ValueError:
        return False
    return len(v) == 10


def _spec(u: _Usage, comp: _Compiler, *, item: bool, declared: Any = None) -> FieldSpec:
    from coquill_engine.expr import model

    ofield = declared
    ftype, source, conflict = _resolve(
        u, getattr(ofield, "type", None) if ofield is not None else None
    )
    if conflict is not None:
        comp.find(
            "TPL012",
            u.first,
            subject=u.name,
            name=u.name,
            a=_EVIDENCE_WORDS[conflict[0]],
            b=_EVIDENCE_WORDS[conflict[1]],
        )
    if ftype in (FieldType.TEXT, FieldType.TEXT_BLOCK) and u.truth and u.printed:
        comp.find("TPL025", u.first, subject=u.name, name=u.name)
    label = _label(u.name)
    when = model.disj(u.whens) if u.whens else None
    spec = FieldSpec(
        name=u.name,
        type=ftype,
        type_source=source,
        label=label,
        ask=_ask(label, ftype),
        when=model.ref(when) if when is not None else None,
        open_choice=u.open_choice and ftype is FieldType.CHOICE,
        occurrences=list(u.occurrences),
    )
    if ftype is FieldType.CHOICE:
        spec.choices = [
            ChoiceSpec(key=k, label=_label(k), derived=True, tested_at=list(locs))
            for k, locs in u.str_lits.items()
        ]
    if ftype is FieldType.LIST:
        spec.loop_var = u.loop_var
        sub = getattr(ofield, "fields", None) or {}
        spec.item_fields = {
            a: _spec(u.items[a], comp, item=True, declared=sub.get(a))
            for a in u.item_order
        }
    elif u.items:
        # Attributes read through a name that is never looped over cannot
        # happen (TPL016 rejects them); kept for safety.
        pass
    return spec


_PROPAGATE_EQ = (FieldType.DATE, FieldType.NUMBER, FieldType.MONEY, FieldType.BOOLEAN)


def _unify_ordered(
    specs: dict[str, FieldSpec],
    usages: dict[str, _Usage],
    comp,
    overlay: Overlay | None = None,
) -> None:
    """A comparison between two fields (ordered, ``==`` or ``!=``): both
    share a type. A side is *typed* by the overlay, else by the template,
    else by its name (date, money, email, boolean prefix). The untyped side
    takes the typed side's type; both typed and different is TPL027. With
    neither typed, an ordered comparison makes both numbers; an equality
    leaves both text (DESIGN §4.3; coordinator ruling N1)."""

    def typed(name: str, spec: FieldSpec) -> FieldType | None:
        if overlay is not None and name in overlay.fields:
            od = overlay.fields[name].type
            if od is not None:
                return od
        if spec.type_source in ("template", "name_suffix"):
            return spec.type
        return None

    done: set[frozenset[str]] = set()
    for name, u in usages.items():
        pairs = [(o, True) for o in u.ordered_with] + [(o, False) for o in u.equal_with]
        for other, ordered in pairs:
            pair = frozenset((name, other))
            if pair in done or name not in specs or other not in specs:
                continue
            done.add(pair)
            a, b = specs[name], specs[other]
            ta, tb = typed(name, a), typed(other, b)
            if ta is not None and tb is not None:
                if ta is not tb:
                    comp.find(
                        "TPL027",
                        u.first,
                        subject=name,
                        left=name,
                        left_type=ta.value,
                        right=other,
                        right_type=tb.value,
                    )
                continue
            t = ta or tb
            if t is None:
                if not ordered:
                    continue
                t = FieldType.NUMBER
            elif not ordered and t not in _PROPAGATE_EQ:
                continue
            for s, ts in ((a, ta), (b, tb)):
                if ts is None:
                    s.type_source = "template"
                    if s.type is not t:
                        s.type = t
                        s.ask = _ask(s.label, t)


def _gates(fields: dict[str, FieldSpec]) -> None:
    def add(target: FieldSpec | None, who: str) -> None:
        if target is not None and who not in target.gates:
            target.gates.append(who)

    for name, spec in fields.items():
        if spec.when is not None:
            for n in spec.when.names:
                if "." not in n:
                    add(fields.get(n), name)
        if spec.type is FieldType.LIST:
            prefix = (spec.loop_var or "") + "."
            for attr, item in spec.item_fields.items():
                if item.when is None:
                    continue
                for n in item.when.names:
                    if n.startswith(prefix):
                        add(spec.item_fields.get(n[len(prefix) :]), attr)
                    elif "." not in n:
                        add(fields.get(n), f"{name}.{attr}")


def _groups(comp: _Compiler, order: list[str]) -> list[GroupSpec]:
    if not comp.headings:
        return []
    groups: dict[int, GroupSpec] = {}
    used_ids: set[str] = set()
    for name in order:
        para = comp.first_body_para.get(name)
        if para is None:
            continue
        heading = None
        for idx, title in comp.headings:
            if idx <= para:
                heading = (idx, title)
            else:
                break
        if heading is None:
            continue
        g = groups.get(heading[0])
        if g is None:
            base = (
                re.sub(r"[^a-z0-9]+", "_", heading[1].lower()).strip("_") or "section"
            )
            gid, n = base, 2
            while gid in used_ids:
                gid, n = f"{base}_{n}", n + 1
            used_ids.add(gid)
            g = GroupSpec(id=gid, title=heading[1])
            groups[heading[0]] = g
        g.fields.append(name)
    return [groups[k] for k in sorted(groups)]


# ---------------------------------------------------------------------------
# Choices against the overlay (ENG-2): TPL013 / TPL014, and the `other` key


def _choice_findings(
    fields: dict[str, FieldSpec], overlay: Overlay, comp: _Compiler
) -> None:
    def check(spec: FieldSpec, ofield: Any, path: str) -> None:
        if ofield is None or not ofield.choices or spec.type is not FieldType.CHOICE:
            return
        declared = list(ofield.choices)
        tested = {c.key: c.tested_at for c in spec.choices if c.derived and c.tested_at}
        for key, locs in tested.items():
            if key not in declared:
                for loc in locs:
                    comp.find(
                        "TPL013",
                        loc,
                        subject=path,
                        name=path,
                        value=key,
                        choices=", ".join(declared),
                    )
        for key in declared:
            if key not in tested:
                comp.find(
                    "TPL014",
                    SourceLocation(part="coquill.yaml", story=Story.OVERLAY),
                    subject=path,
                    name=path,
                    value=key,
                )

    for name, spec in fields.items():
        ofield = overlay.fields.get(name)
        check(spec, ofield, name)
        if spec.type is FieldType.LIST and ofield is not None:
            for attr, item in spec.item_fields.items():
                check(item, ofield.fields.get(attr), f"{name}.{attr}")


def _add_other(fields: dict[str, FieldSpec], overlay: Overlay | None) -> None:
    """The automatic ``other`` key ("Something else").

    A choice derived from template tests always has a case where none of the
    tested values applies: the explicit ``else``/``!=`` branch
    (``open_choice``), or the implicit empty else of an ``if``/``elif`` chain
    without one, where the clause is simply left out. So ``other`` is added
    unless the overlay declares the field's choices (its keys are then the
    whole set) or, with an explicit else, an overlay-only key already reaches
    it. The implicit case is recorded by the ``other`` ChoiceSpec itself
    (``derived=True``, empty ``tested_at``) while ``open_choice`` stays False.
    """

    def declared(path: tuple[str, ...]) -> bool:
        if overlay is None:
            return False
        of = overlay.fields.get(path[0])
        if of is not None and len(path) == 2:
            of = of.fields.get(path[1])
        return bool(of is not None and of.choices)

    def one(spec: FieldSpec, path: tuple[str, ...]) -> None:
        if spec.type is not FieldType.CHOICE:
            return
        if not any(c.derived and c.tested_at for c in spec.choices):
            return  # not derived from template tests
        if any(c.key == "other" for c in spec.choices):
            return
        if any(not c.derived for c in spec.choices):
            return  # an overlay-only key covers the remaining case
        if declared(path) and not spec.open_choice:
            return  # the declared keys are the whole set
        spec.choices.append(
            ChoiceSpec(key="other", label="Something else", derived=True)
        )

    for name, spec in fields.items():
        one(spec, (name,))
        for attr, item in spec.item_fields.items():
            one(item, (name, attr))


# ---------------------------------------------------------------------------


def compile_source(
    source: TemplateSource,
    overlay: Overlay | None,
    *,
    pack_name: str,
    overlay_sha256: str | None,
) -> CompiledTemplate:
    """Pure function (no I/O): the whole derivation of DESIGN.md §4.3."""
    import coquill_engine
    from coquill_engine.expr.environment import make_environment
    from coquill_engine.lint import naming
    from coquill_engine.template import cache
    from coquill_engine.template import overlay as overlay_mod
    from coquill_engine.word import structure

    comp = _Compiler(make_environment(purpose="compile"))
    parts = sorted(
        (p for p in source.parts if p.rendered and p.story in _STORY_RANK),
        key=lambda p: (_STORY_RANK[p.story], _natural(p.part)),
    )
    for part in parts:
        comp.compile_part(part)

    # A name the overlay declares as a computed value (and not also as a
    # field) is printable by name (DESIGN §8.5): it is not asked, so it is
    # not a field. A clash with a declared field stays OVL009 (merge).
    if overlay is not None:
        computed_only = set(overlay.computed) - set(overlay.fields)
        comp.order = [n for n in comp.order if n not in computed_only]
    fields: dict[str, FieldSpec] = {}
    for name in comp.order:
        fields[name] = _spec(
            comp.fields[name],
            comp,
            item=False,
            declared=overlay.fields.get(name) if overlay is not None else None,
        )
    _unify_ordered(fields, comp.fields, comp, overlay)
    for var, loc in comp.loop_vars.items():
        if var in fields:
            comp.find("TPL019", loc, subject=var, name=var)
    _gates(fields)
    groups = _groups(comp, comp.order)
    in_group = {n: g.id for g in groups for n in g.fields}
    for i, name in enumerate(comp.order):
        fields[name].order = i
        fields[name].group = in_group.get(name)

    display = pack_name.replace("_", " ")
    compiled = CompiledTemplate(
        schema=coquill_engine.COMPILED_SCHEMA,
        engine_version=coquill_engine.ENGINE_VERSION,
        cache_key=cache.cache_key(source.sha256, overlay_sha256),
        pack=pack_name,
        template=TemplateInfo(
            file=Path(source.path).name,
            sha256=source.sha256,
            size=0,
            parts=[p.part for p in source.parts],
        ),
        overlay=OverlayInfo(file=None, sha256=None, schema=None, display_name=display),
        fields=fields,
        tree=comp.tree,
        groups=groups,
        order=list(comp.order),
        tagged_properties=list(dict.fromkeys(comp.tagged_properties)),
    )
    findings = comp.findings
    findings.extend(structure.lint_structure(source, compiled.tree))
    findings.extend(naming.lint_names(compiled.fields))
    if overlay is not None:
        meta = overlay.meta
        compiled.overlay = OverlayInfo(
            file="coquill.yaml",
            sha256=overlay_sha256,
            schema=overlay.coquill,
            display_name=meta.display_name or display,
            status=meta.status,
            declared_status=meta.status,
            version=meta.version,
            aliases=list(meta.aliases),
            description=meta.description,
            locale=meta.locale,
            timezone=meta.timezone,
            category=meta.category,
        )
        findings.extend(
            overlay_mod.merge(compiled, overlay, template_sha256=source.sha256)
        )
        comp.findings = []
        _choice_findings(compiled.fields, overlay, comp)
        findings.extend(comp.findings)
    _add_other(compiled.fields, overlay)
    comp.findings = []
    findings = _after_merge(compiled, comp, findings)
    findings.extend(comp.findings)
    compiled.findings = findings
    return compiled


def _iter_tree(nodes_: list[TreeNode]):
    for n in nodes_:
        yield n
        for b in n.branches:
            yield from _iter_tree(b.body)
        yield from _iter_tree(n.body)


def _after_merge(
    compiled: CompiledTemplate, comp: _Compiler, findings: list[Finding]
) -> list[Finding]:
    """Steps that need the overlay's settings (required, min_items).

    * A list's ``min_items`` defaults to 1 when the list is required (every
      reachable field is, unless the overlay says ``required: false``), else 0.
    * DOC007/DOC008 (a block may empty a cell / every row of a table) are
      dropped for a ``for`` over a list whose ``min_items`` is at least 1: a
      loop that runs at least once cannot empty it. ``if`` blocks keep them.
    * TPL026: an optional field in an ordered comparison.
    """
    fields = compiled.fields
    for spec in fields.values():
        if spec.type is FieldType.LIST and spec.min_items is None:
            spec.min_items = 1 if spec.required else 0

    loops: dict[tuple[str, int | None], str] = {}
    for node in _iter_tree(compiled.tree):
        if node.kind == "for" and node.iter:
            loops[(node.location.part, node.location.paragraph)] = node.iter

    def nonempty_loop(f: Finding) -> bool:
        data = f.data or {}
        kind = data.get("kind") or data.get("tag_kind")
        if kind is not None and kind != "for":
            return False
        name = data.get("list") or data.get("list_name") or data.get("iter")
        if name is None and f.location is not None:
            name = loops.get((f.location.part, f.location.paragraph))
        spec = fields.get(name) if name else None
        return bool(
            spec is not None
            and spec.type is FieldType.LIST
            and (spec.min_items or 0) >= 1
        )

    kept = [
        f for f in findings if not (f.code in ("DOC007", "DOC008") and nonempty_loop(f))
    ]

    def literal_check(path: str, spec: FieldSpec, u: _Usage) -> None:
        # an ordered comparison with a string: the field must be a date and
        # the string an ISO date (ruling N3b); anything else fails at render
        for v in u.ordered_strs:
            if spec.type is FieldType.DATE and _iso_date(v):
                continue
            comp.find(
                "TPL027",
                u.first,
                subject=path,
                left=path,
                left_type=spec.type.value,
                right=f"'{v}'",
                right_type="an ISO date" if _iso_date(v) else "text",
            )

    for name, spec in fields.items():
        u = comp.fields.get(name)
        if u is None:
            continue
        literal_check(name, spec, u)
        if u.compared and not spec.required:
            comp.find("TPL026", u.first, subject=name, name=name)
        for attr, item in spec.item_fields.items():
            iu = u.items.get(attr)
            if iu is None:
                continue
            path = f"{name}.{attr}"
            literal_check(path, item, iu)
            if iu.compared and not item.required:
                comp.find("TPL026", iu.first, subject=path, name=path)
    return kept


def _natural(s: str) -> list[Any]:
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]
