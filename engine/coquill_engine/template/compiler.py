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
    """Everything the walk learned about one node: a field, an item field
    (key ``list.attr``) or an overlay computed value (DESIGN §4.3a)."""

    name: str
    key: str = ""
    printed: bool = False
    truth: bool = False
    filtered: bool = False  # used through a filter (|upper, |date...)
    compared: bool = False  # in a comparison (==, !=, <, <=, >, >=, in)
    cmp_other: bool = False  # a comparison other than ==/!=/in vs a string
    empty_cmp: bool = False  # compared with '' (§25: no type claim)
    # fixed-by-use claims (tier 2)
    iterated: bool = False
    list_join: bool = False  # |join on the bare name
    numeric: bool = False  # number literal, in_words, * or /
    date_lit: bool = False  # ordered comparison with an ISO date string
    bool_lit: bool = False  # compared with true/false
    filter_types: list[str] = field(default_factory=list)
    str_lits: dict[str, list[SourceLocation]] = field(default_factory=dict)
    ordered_strs: list[str] = field(default_factory=list)  # x < '2026-01-01'
    open_choice: bool = False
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
        # the type graph (DESIGN §4.3a): every node by key, and the edges
        self.nodes: dict[str, _Usage] = {}
        self.edges: list[tuple[str, str]] = []
        self.final: dict[str, tuple[FieldType, str]] = {}
        self.ordered_keys: set[str] = set()
        self.arith_operands: list[tuple[str, str]] = []  # (computed, field)
        self.class_of: dict[str, list[str]] = {}  # node key -> its class
        # (node key, term class, term source, location): §24 RC7
        self.term_checks: list[tuple[str, str, str, Any]] = []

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
            str(data.get("value", "")) + "\0" + str(data.get("field", "")),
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
            u = self.nodes.get(name) or _Usage(name=name, key=name, first=loc)
            u.first = u.first or loc
            self.fields[name] = u
            self.nodes[name] = u
            self.order.append(name)
            if pc.story is Story.BODY and loc.paragraph is not None:
                self.first_body_para[name] = loc.paragraph
        return u

    def item_usage(self, list_name: str, attr: str, loc: SourceLocation) -> _Usage:
        lu = self.fields[list_name]
        u = lu.items.get(attr)
        if u is None:
            u = _Usage(name=attr, key=f"{list_name}.{attr}", first=loc)
            lu.items[attr] = u
            self.nodes[u.key] = u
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

        def side(n: Any, okind: str, *, printed: bool, truth: bool) -> Any:
            """A value position: records the occurrence and the filter claims,
            and returns the term (see :meth:`_Compiler.term`)."""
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
                return self.term(n, None)
            u = occ(b, okind, filters)
            if u is None:
                return None
            if b.op == "name" and "join" in filters and _join_attribute(n) is None:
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
            attr = _join_attribute(n) if b.op == "name" else None
            if attr is not None:
                item = self.item_usage(b.value, attr, loc)
                item.printed = True
                item.occurrences.append(
                    Occurrence(kind="output", location=loc, filters=["join"])
                )
                item.whens.append(None)
            self.filter_claims(u, filters)
            if filters:
                u.filtered = True
                return self.term(n, u)
            u.printed |= printed
            u.truth |= truth
            return ("node", u)

        def compare(op: str, lhs: Any, rhs: Any) -> None:
            self.compare_terms(
                op,
                side(lhs, kind, printed=False, truth=False),
                side(rhs, kind, printed=False, truth=False),
                loc,
            )

        def walk(n: Any, negated: bool = False) -> None:
            if n.op in ("and", "or"):
                for a in n.args:
                    walk(a)
            elif n.op == "not":
                walk(n.args[0], negated=True)
            elif n.op == "cmp":
                compare(n.value, n.args[0], n.args[1])
            elif n.op == "in":
                t = side(n.args[0], kind, printed=False, truth=False)
                u = self.in_list(t, n.args[1], loc)
                if u is not None and negated:
                    u.open_choice = True
            elif n.op in ("name", "attr", "filter"):
                side(n, kind, printed=(kind == "output"), truth=(kind == "test"))
            elif n.op == "arith":
                for a in n.args:
                    side(a, kind, printed=False, truth=False)

        walk(e)

    # -- the type graph (DESIGN §4.3a) ---------------------------------------

    def term(self, n: Any, u: _Usage | None) -> Any:
        """A comparison side and its class (§21 "Comparison sides"):
        ``("node", u)``, ``("const", v)``, ``("number", None, src)`` for
        ``x|length`` and the numeric loop built-ins, ``("text", None, src)``
        for ``x|upper/lower/trim/title/capitalize``, or ``None`` when the
        class is unknown (claims nothing)."""
        from coquill_engine.expr import model

        if n.op == "const":
            return ("const", n.value)
        if n.op == "loop":
            if n.value in ("first", "last"):
                return None
            return ("number", None, model.to_source(n))
        if n.op == "filter":
            from coquill_engine.values.filters import RESULT_CLASS

            cls = RESULT_CLASS[n.value]
            if cls == "same":
                inner = n.args[0]
                return self.term(inner, u) if inner.op == "filter" else None
            if cls in ("number", "text"):
                return (cls, None, model.to_source(n))
            return None  # list: compared with nothing meaningful
        if n.op in ("name", "attr") and u is not None:
            return ("node", u)
        return None

    def literal_vs_term(self, term: Any, v: Any, loc) -> None:
        """A literal of the wrong class against a number or text term."""
        if term is None or term[0] not in ("number", "text") or v is None:
            return
        is_num = isinstance(v, (int, float)) and not isinstance(v, bool)
        bad = (term[0] == "number" and not is_num) or (term[0] == "text" and is_num)
        if not bad:
            return
        from coquill_engine.expr import model

        lit = model.to_source(model.Expr("const", v))
        self.find(
            "TPL027",
            loc,
            subject=term[2],
            left=term[2],
            left_type=term[0],
            right=lit,
            right_type="number" if is_num else "text",
            expr=f"{term[2]} {lit}",
        )

    def filter_claims(self, u: _Usage, filters: list[str]) -> None:
        from coquill_engine.values.filters import TYPE_FILTERS

        for f in filters:
            if f == "join":
                u.list_join = True
            elif f == "in_words":
                u.numeric = True
            elif f in TYPE_FILTERS:
                u.filter_types.append(TYPE_FILTERS[f])

    def compare_terms(self, op: str, a: Any, b: Any, loc) -> None:
        ordered = op in ("<", "<=", ">", ">=")
        for x, y in ((a, b), (b, a)):
            if y is not None and y[0] == "const":
                self.literal_vs_term(x, y[1], loc)
                if y[1] == "" and op in ("==", "!=") and x and x[0] == "node":
                    # §25 RD1: claims nothing about the type and does not stop
                    # other tests from typing it; only a bare truth test
                    # beside it stays text. A skipped value equals '' (§24
                    # RC2), so no TPL026 is needed for this comparison.
                    x[1].empty_cmp = True
                    continue
            if x is None or x[0] != "node":
                continue
            u = x[1]
            u.compared = True
            if y is not None and y[0] == "const":
                v = y[1]
                if isinstance(v, bool):
                    u.bool_lit = True
                    u.cmp_other = True
                elif isinstance(v, str):
                    if ordered:
                        u.ordered_strs.append(v)
                        u.cmp_other = True
                        if _iso_date(v):
                            u.date_lit = True
                    else:
                        u.str_lits.setdefault(v, []).append(loc)
                        if op == "!=":
                            u.open_choice = True
                elif isinstance(v, (int, float)):
                    u.numeric = True
                    u.cmp_other = True
                else:
                    u.cmp_other = True
            elif y is not None and y[0] == "number":
                u.numeric = True
                u.cmp_other = True
                self.term_checks.append((u.key, "number", y[2], loc))
            elif y is not None and y[0] == "text":
                u.cmp_other = True
                self.term_checks.append((u.key, "text", y[2], loc))
            else:
                u.cmp_other = True
        if a and b and a[0] == "node" and b[0] == "node":
            self.edges.append((a[1].key, b[1].key))
            if ordered:
                self.ordered_keys |= {a[1].key, b[1].key}

    def in_list(self, t: Any, lst: Any, loc) -> _Usage | None:
        for c in lst.args:
            self.literal_vs_term(t, c.value, loc)
        if t is None or t[0] != "node":
            return None
        u = t[1]
        u.compared = True
        for c in lst.args:
            v = c.value
            if isinstance(v, bool):
                u.bool_lit = True
                u.cmp_other = True
            elif isinstance(v, str):
                if v != "":  # §23 RB8: never a choice key
                    u.str_lits.setdefault(v, []).append(loc)
                else:
                    u.empty_cmp = True
            elif isinstance(v, (int, float)):
                u.numeric = True
                u.cmp_other = True
        return u

    def overlay_claims(self, overlay: Overlay) -> None:
        """Overlay rules and computed values join the same graph (§4.3a)."""
        from coquill_engine.expr import model

        for name in overlay.computed:
            if name not in overlay.fields and name not in self.nodes:
                self.nodes[name] = _Usage(name=name, key=name)

        def term(n: Any) -> Any:
            b, filters = n, []
            while b.op == "filter":
                filters.insert(0, b.value)
                b = b.args[0]
            u = self.nodes.get(b.value) if b.op == "name" else None
            if u is not None:
                self.filter_claims(u, filters)
            return self.term(n, u)

        def cond(n: Any) -> None:
            if n.op in ("and", "or", "not"):
                for a in n.args:
                    cond(a)
            elif n.op == "cmp":
                self.compare_terms(n.value, term(n.args[0]), term(n.args[1]), None)
            elif n.op == "in":
                self.in_list(term(n.args[0]), n.args[1], None)
            elif n.op == "arith":
                arith(n, None)
            elif n.op == "filter":
                term(n)

        def chain(n: Any) -> list[Any]:
            """The operands of a ``+``/``-`` chain."""
            if n.op == "arith" and n.value in ("+", "-"):
                return [x for a in n.args for x in chain(a)]
            return [n]

        def arith(n: Any, owner: _Usage | None, numeric: bool = False) -> None:
            """§23 RB2: ``+``/``-`` join their operands' class (and the
            computed value's); with a quoted string among them it joins text
            and claims nothing; under ``*`` or ``/`` every operand is numeric.
            Field operands of a numeric ``+``/``-`` are checked after typing
            (OVL017)."""
            if n.op == "arith" and n.value in ("+", "-"):
                ops = chain(n)
                if any(o.op == "const" and isinstance(o.value, str) for o in ops):
                    return  # text join (designed)
                for o in ops:
                    if o.op == "arith":
                        arith(o, owner, numeric)
                        continue
                    t = term(o)
                    if t is None:
                        continue
                    if t[0] == "node":
                        if numeric:
                            t[1].numeric = True
                        elif owner is not None:
                            self.edges.append((owner.key, t[1].key))
                        if owner is not None:
                            self.arith_operands.append((owner.key, t[1].key))
                    elif owner is not None and (
                        t[0] == "number"
                        or (t[0] == "const" and isinstance(t[1], (int, float)))
                    ):
                        owner.numeric = True
                return
            if n.op == "arith":  # * and /: numeric, no edge
                if owner is not None:
                    owner.numeric = True
                for a in n.args:
                    if a.op == "arith":
                        arith(a, owner, True)
                        continue
                    t = term(a)
                    if t and t[0] == "node":
                        t[1].numeric = True
                return
            t = term(n)
            if t is None or owner is None:
                return
            if t[0] == "node":
                if numeric:
                    t[1].numeric = True
                else:
                    self.edges.append((owner.key, t[1].key))
            elif t[0] == "number" or (
                t[0] == "const" and isinstance(t[1], (int, float))
            ):
                owner.numeric = True

        for name, oc in overlay.computed.items():
            owner = self.nodes.get(name)
            try:
                e = model.parse(oc.expr, allow_arith=True)
            except model.UnsupportedExpression:
                continue  # OVL007 (merge)
            if e.op in ("arith", "name", "filter", "const"):
                arith(e, owner)
            else:
                cond(e)
        for r in overlay.rules:
            for src in (r.check, r.when):
                if not src:
                    continue
                try:
                    cond(model.parse(src, allow_arith=True))
                except model.UnsupportedExpression:
                    continue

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
    "list": "a list (looped over or joined)",
    "printed": "printed text",
    "numeric": "a number (compared with a number or multiplied)",
    "number": "a number",
    "date": "a date",
    "money": "money",
    "boolean": "a yes/no value",
}
_NUMERIC_OK = (FieldType.NUMBER, FieldType.MONEY)


def _iso_date(v: str) -> bool:
    import datetime as _dt

    try:
        _dt.date.fromisoformat(v)
    except ValueError:
        return False
    return len(v) == 10


def _named(name: str) -> FieldType | None:
    """Tier 3: the prefix beats the suffix (``has_end_date`` is boolean)."""
    from coquill_engine.values.types import BOOLEAN_PREFIXES, SUFFIX_TYPES

    leaf = name.rsplit(".", 1)[-1]
    if leaf.startswith(BOOLEAN_PREFIXES):
        return FieldType.BOOLEAN
    for suffix, ftype in SUFFIX_TYPES:
        if leaf.endswith(suffix):
            return ftype
    return None


def _fixed(u: _Usage) -> list[str]:
    """Tier 2 claims, as type names; ``numeric`` is met by number or money."""
    out: list[str] = []

    def add(t: str) -> None:
        if t not in out:
            out.append(t)

    if u.iterated or u.list_join:
        add("list")
    for t in u.filter_types:
        add(t)
    if u.date_lit:
        add("date")
    if u.bool_lit:
        add("boolean")
    if u.numeric:
        add("numeric")
    return out


def _agree(types: list[str]) -> str | None | bool:
    """One type for a set of claims (``numeric`` meets number/money), None
    for no claim, False for a conflict."""
    concrete = [t for t in dict.fromkeys(types) if t != "numeric"]
    if len(concrete) > 1:
        return False
    if "numeric" in types:
        if not concrete:
            return "numeric"
        return concrete[0] if concrete[0] in ("number", "money") else False
    return concrete[0] if concrete else None


def _clash(items: list[Any], key=lambda x: x) -> tuple[Any, Any]:
    """The first pair that does not agree (§23 RB7: never raises; numeric
    agrees with number and with money, so the pair may not involve the
    first item)."""
    for i, a in enumerate(items):
        for b in items[i + 1 :]:
            if _agree([key(a), key(b)]) is False:
                return a, b
    return items[0], items[-1]


def _declared_types(overlay: Overlay | None) -> dict[str, FieldType]:
    out: dict[str, FieldType] = {}
    if overlay is None:
        return out
    for name, of in overlay.fields.items():
        if of.type is not None:
            out[name] = of.type
        for attr, iof in of.fields.items():
            if iof.type is not None:
                out[f"{name}.{attr}"] = iof.type
    for name, oc in overlay.computed.items():
        if oc.type is not None and name not in overlay.fields:
            out[name] = oc.type
    return out


def _resolve_types(comp: _Compiler, overlay: Overlay | None) -> None:
    """DESIGN §4.3a: one algorithm for the whole pack, independent of order.

    Each node resolves by its own strongest tier (declared, fixed by use,
    named); the members of a class (connected by comparisons and by ``+``/``-``
    in computed values) must agree, else TPL027; unclaimed members inherit the
    class type; a class with no claim is a choice, a boolean or text (step 3).
    Writes ``comp.final[key] = (type, type_source)``."""
    declared = _declared_types(overlay)
    nodes = comp.nodes
    own: dict[str, tuple[str | None, str]] = {}  # key -> (type, tier)
    for key, u in nodes.items():
        fixed = _fixed(u)
        d = declared.get(key)
        if d is not None:
            for f in fixed:
                if _agree([d.value, f]) is False:
                    comp.find(
                        "OVL004",
                        u.first,
                        subject=key,
                        name=key,
                        declared=d.value,
                        derived=_EVIDENCE_WORDS.get(f, f),
                    )
            if (
                d in (FieldType.TEXT, FieldType.TEXT_BLOCK, FieldType.EMAIL)
                and u.str_lits
                and not fixed
            ):
                # §7.2: a field the template tests as a choice may not be
                # declared free text (its branches would silently miss)
                comp.find(
                    "OVL004",
                    u.first,
                    subject=key,
                    name=key,
                    declared=d.value,
                    derived="choice",
                )
            own[key] = (d.value, "overlay")
            continue
        if fixed:
            t = _agree(fixed)
            if t is False:
                a, b = _clash(fixed)
                comp.find(
                    "TPL012",
                    u.first,
                    subject=key,
                    name=key,
                    a=_EVIDENCE_WORDS.get(a, a),
                    b=_EVIDENCE_WORDS.get(b, b),
                )
                t = fixed[0]
            if t == "numeric":
                # numeric is met by money: a money name keeps money
                n = _named(key)
                if n in _NUMERIC_OK:
                    t = n.value
            own[key] = (t, "template")
            continue
        n = _named(key)
        own[key] = (n.value if n else None, "name_suffix")

    # classes: union-find over the edges
    parent = {k: k for k in nodes}

    def root(k: str) -> str:
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    for a, b in comp.edges:
        if a in parent and b in parent:
            ra, rb = root(a), root(b)
            if ra != rb:
                parent[max(ra, rb)] = min(ra, rb)
    classes: dict[str, list[str]] = {}
    for k in nodes:
        classes.setdefault(root(k), []).append(k)
    for members in classes.values():
        for k in members:
            comp.class_of[k] = members

    for members in classes.values():
        claimed = [(k, own[k][0]) for k in members if own[k][0] is not None]
        t = _agree([c for _, c in claimed])
        if t is False:
            first, other = _clash(claimed, key=lambda c: c[1])
            rest = [k for k in members if k not in (first[0], other[0])]
            left = first[0] + (f" (with {', '.join(rest)})" if rest else "")
            comp.find(
                "TPL027",
                nodes[first[0]].first,
                subject=first[0],
                left=left,
                left_type=first[1],
                right=other[0],
                right_type=other[1],
                members=", ".join(f"{k} ({own[k][0] or '-'})" for k in members),
            )
            for k in members:
                tk = own[k][0]
                comp.final[k] = (
                    FieldType(tk) if tk and tk != "numeric" else FieldType.TEXT,
                    own[k][1] if tk else "default",
                )
            continue
        if t is not None:
            ftype = FieldType.NUMBER if t == "numeric" else FieldType(t)
            for k in members:
                tier = own[k][1] if own[k][0] is not None else "template"
                comp.final[k] = (ftype, tier if tier != "overlay" else "template")
            continue
        # step 3: no claim anywhere in the class
        us = [nodes[k] for k in members]
        compared = [u for u in us if u.compared]
        if (
            compared
            and not any(u.cmp_other for u in us)
            and any(u.str_lits for u in us)
        ):
            ftype, src = FieldType.CHOICE, "template"
        elif comp.ordered_keys & set(members):
            # an ordered comparison between unclaimed fields: numbers (F9)
            ftype, src = FieldType.NUMBER, "template"
        elif all(
            u.truth and not (u.printed or u.filtered or u.compared or u.empty_cmp)
            for u in us
        ):
            ftype, src = FieldType.BOOLEAN, "template"
        else:
            ftype, src = FieldType.TEXT, "default"
        for k in members:
            comp.final[k] = (ftype, src)

    # §24 RC7: a filter result against a field of another class
    for key, cls, src, loc in comp.term_checks:
        ftype = comp.final.get(key, (FieldType.TEXT, ""))[0]
        ok = (
            ftype
            in (FieldType.TEXT, FieldType.TEXT_BLOCK, FieldType.EMAIL, FieldType.CHOICE)
            # §25 RD3: a date equals its ISO string (§5.2)
            or (ftype is FieldType.DATE and src.endswith("|iso"))
            if cls == "text"
            else ftype in _NUMERIC_OK
        )
        if not ok:
            comp.find(
                "TPL027",
                loc or nodes[key].first,
                subject=key,
                left=src,
                left_type=cls,
                right=key,
                right_type=ftype.value,
                expr=f"{src} {key}",
            )

    # literals against a typed class
    for key, u in nodes.items():
        ftype = comp.final[key][0]
        lits = [(v, False) for v in u.str_lits] + [(v, True) for v in u.ordered_strs]
        for v, ordered in lits:
            if ftype is FieldType.DATE and _iso_date(v):
                continue
            if (
                ftype
                in (
                    FieldType.CHOICE,
                    FieldType.TEXT,
                    FieldType.TEXT_BLOCK,
                    FieldType.EMAIL,
                )
                and not ordered
            ):
                continue
            comp.find(
                "TPL027",
                u.first,
                subject=key,
                left=key,
                left_type=ftype.value,
                right=f"'{v}'",
                right_type="an ISO date" if _iso_date(v) else "text",
            )


def _spec(u: _Usage, comp: _Compiler, *, item: bool, declared: Any = None) -> FieldSpec:
    from coquill_engine.expr import model

    ftype, source = comp.final.get(u.key, (FieldType.TEXT, "default"))
    if ftype is FieldType.LIST and u.printed:
        comp.find(
            "TPL012",
            u.first,
            subject=u.key,
            name=u.key,
            a=_EVIDENCE_WORDS["list"],
            b=_EVIDENCE_WORDS["printed"],
        )
    if ftype in (FieldType.TEXT, FieldType.TEXT_BLOCK) and u.truth and u.printed:
        comp.find("TPL025", u.first, subject=u.key, name=u.key)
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
        spec.item_fields = {a: _spec(u.items[a], comp, item=True) for a in u.item_order}
    return spec


def _computed_reads(overlay: Overlay | None) -> dict[str, set[str]]:
    """Computed name -> every name it reads, through other computed values."""
    from coquill_engine.expr import model

    direct: dict[str, list[str]] = {}
    for name, oc in (overlay.computed if overlay is not None else {}).items():
        try:
            direct[name] = model.names(model.parse(oc.expr, allow_arith=True))
        except model.UnsupportedExpression:
            direct[name] = []
    out: dict[str, set[str]] = {}
    for name in direct:
        seen: set[str] = set()
        todo = list(direct[name])
        while todo:
            n = todo.pop()
            if n in seen or n == name:
                continue
            seen.add(n)
            todo.extend(direct.get(n, []))
        out[name] = seen
    return out


def _gates(
    fields: dict[str, FieldSpec], computed_reads: dict[str, set[str]] | None = None
) -> None:
    """``gates`` of each field. A computed name in a condition stands for the
    fields it reads (§23 RB10): they are gates too."""
    reads = computed_reads or {}

    def add(target: FieldSpec | None, who: str) -> None:
        if target is not None and who not in target.gates:
            target.gates.append(who)

    def expand(names: list[str]) -> list[str]:
        out: list[str] = []
        for n in names:
            for m in [n, *sorted(reads.get(n, ()))]:
                if m not in out:
                    out.append(m)
        return out

    for name, spec in fields.items():
        if spec.when is not None:
            for n in expand(spec.when.names):
                if "." not in n:
                    add(fields.get(n), name)
        if spec.type is FieldType.LIST:
            prefix = (spec.loop_var or "") + "."
            for attr, item in spec.item_fields.items():
                if item.when is None:
                    continue
                for n in expand(item.when.names):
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
        # §23 RB6: every string literal the template compares the field with,
        # whatever type the template side would derive
        if ofield is None or not ofield.choices:
            return
        u = comp.nodes.get(path)
        declared = list(ofield.choices)
        tested = {k: v for k, v in (u.str_lits if u else {}).items() if k != ""}
        # a key is tested when any field compared with this one tests it
        # (`plan == previous_plan` beside `plan == 'gold'`)
        in_class = set(tested)
        for k in comp.class_of.get(path, [path]):
            other = comp.nodes.get(k)
            if other is not None:
                in_class |= {v for v in other.str_lits if v != ""}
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
            if key not in in_class:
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
        comp.overlay_claims(overlay)
    _resolve_types(comp, overlay)
    fields: dict[str, FieldSpec] = {}
    for name in comp.order:
        fields[name] = _spec(comp.fields[name], comp, item=False)
    for var, loc in comp.loop_vars.items():
        if var in fields:
            comp.find("TPL019", loc, subject=var, name=var)
    _gates(fields, _computed_reads(overlay))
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
    for name, cspec in compiled.computed.items():
        if cspec.type is None and name in comp.final:
            ftype = comp.final[name][0]
            if ftype in (FieldType.NUMBER, FieldType.MONEY, FieldType.DATE):
                cspec.type = ftype  # from its class (§4.3a)
    comp.findings = []
    findings = _after_merge(compiled, comp, findings)
    _computed_gates(compiled, comp)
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

    def required_loop(name: str | None) -> bool:
        spec = fields.get(name) if name else None
        return bool(
            spec is not None
            and spec.type is FieldType.LIST
            and (spec.min_items or 0) >= 1
        )

    def nonempty_loop(f: Finding) -> bool:
        data = f.data or {}
        blocks = data.get("blocks")
        if blocks:  # word.structure: [{block_kind, list}] per block
            return any(
                b.get("block_kind") == "for" and required_loop(b.get("list"))
                for b in blocks
            )
        if f.location is None:
            return False
        return required_loop(loops.get((f.location.part, f.location.paragraph)))

    kept = [
        f for f in findings if not (f.code in ("DOC007", "DOC008") and nonempty_loop(f))
    ]

    for name, spec in fields.items():
        u = comp.fields.get(name)
        if u is None:
            continue
        if u.compared and not spec.required:
            comp.find("TPL026", u.first, subject=name, name=name)
        for attr, item in spec.item_fields.items():
            iu = u.items.get(attr)
            if iu is None:
                continue
            path = f"{name}.{attr}"
            if iu.compared and not item.required:
                comp.find("TPL026", iu.first, subject=path, name=path)
    return kept


def _computed_gates(compiled: CompiledTemplate, comp: _Compiler) -> None:
    """OVL016 (DESIGN §21 "Computed gates"): a computed value that reads,
    directly or through other computed values, a field every one of whose
    occurrences sits behind a condition reading that same computed value.
    The field can never be asked."""
    computed = compiled.computed
    overlay_loc = SourceLocation(part="coquill.yaml", story=Story.OVERLAY)
    # OVL017 (§23 RB2): a field operand of a numeric + or - needs a number,
    # money or date type; text (or no claim) would be joined as text
    for cname, key in comp.arith_operands:
        ftype = comp.final.get(key, (None, ""))[0]
        if ftype is None and key not in comp.nodes:
            continue
        if ftype not in (FieldType.NUMBER, FieldType.MONEY, FieldType.DATE):
            comp.find("OVL017", overlay_loc, subject=cname, name=cname, field=key)
    if not computed:
        return

    def closure(names: list[str]) -> set[str]:
        """Names read, expanding computed values (cycle-safe)."""
        out: set[str] = set()
        todo = list(names)
        while todo:
            n = todo.pop()
            if n in out:
                continue
            out.add(n)
            if n in computed:
                todo.extend(computed[n].expr.names)
        return out

    for cname in computed:
        reads = closure(computed[cname].expr.names) - {cname}
        for fname in sorted(reads):
            spec = compiled.fields.get(fname)
            if spec is None or not spec.occurrences:
                continue
            if all(
                o.when is not None and cname in closure(o.when.names)
                for o in spec.occurrences
            ):
                comp.find(
                    "OVL016",
                    spec.occurrences[0].location,
                    subject=cname,
                    name=cname,
                    field=fname,
                )
            elif not spec.required or spec.when is not None:
                # OVL018 (§23 RB2): may be absent, so the value may not exist
                comp.find("OVL018", overlay_loc, subject=cname, name=cname, field=fname)


def _natural(s: str) -> list[Any]:
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]
