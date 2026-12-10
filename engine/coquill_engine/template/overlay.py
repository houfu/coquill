"""Overlay loading, validation, merge and drift (ENG-7). Owner: WP-B.

The overlay ``coquill.yaml`` carries what the author reviewed once (wording,
choices, defaults, formats, rules, approval). It never restates structure the
template already expresses (OVL006), and drift between the two is reported,
never silently tolerated (DESIGN.md §7.3).

YAML is read only through ``yamlio.load`` (every scalar a string, §8.6), so
``choices: {yes: ..., no: ...}`` keeps the keys "yes"/"no", ``on: 2026-12-10``
stays a string, and a default ``No`` stays the word "No". Structural settings
go through ``yamlio.to_bool``/``to_int``; defaults stay raw text here and are
parsed by ``values.parse.parse_value`` in :func:`merge`, against the field's
effective type.

YAML line numbers: ``yamlio.load`` returns plain data without marks, so the
loader finds each key's line by a text scan of the file (block and flow
style) and stores them in ``Overlay.lines`` (dotted key path, list indexes
as numbers: ``fields.payment_method.choices.cheque``, ``groups.2.fields``),
so :func:`merge` can locate drift findings. ``lines`` is never written back.
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import Any

from coquill_engine import yamlio
from coquill_engine.errors import NotImplementedYet, OverlayInvalid
from coquill_engine.lint.registry import make
from coquill_engine.schema.common import (
    FieldType,
    Severity,
    SourceLocation,
    Story,
    TemplateStatus,
)
from coquill_engine.schema.compiled import (
    ChoiceSpec,
    CompiledTemplate,
    ComputedSpec,
    ExprRef,
    FieldSpec,
    GroupSpec,
    RuleSpec,
)
from coquill_engine.schema.lint import Finding
from coquill_engine.schema.overlay import (
    STRUCTURE_KEYS,
    Approval,
    Overlay,
    OverlayChoice,
    OverlayComputed,
    OverlayField,
    OverlayGroup,
    OverlayHint,
    OverlayMeta,
    OverlayRule,
    OverlayScrub,
    PackProvenance,
)

OVERLAY_FILE = "coquill.yaml"
SCHEMA_VERSION = 3
SUPPORTED_LOCALE = "en-SG"

TOP_KEYS = (
    "coquill",
    "meta",
    "naming",
    "review",
    "fields",
    "groups",
    "rules",
    "computed",
    "hints",
    "scrub",
)
META_KEYS = (
    "display_name",
    "description",
    "aliases",
    "category",
    "locale",
    "timezone",
    "version",
    "status",
    "approved",
    "provenance",
)
FIELD_KEYS = (
    "label",
    "ask",
    "help",
    "example",
    "type",
    "required",
    "default",
    "format",
    "currency",
    "display",
    "multiline",
    "may_stay_pending",
    "choices",
    "min_items",
    "max_items",
    "fields",
)
CHOICE_KEYS = ("label", "help")
GROUP_KEYS = ("id", "title", "fields")
RULE_KEYS = ("id", "check", "message", "severity", "when", "fields")
COMPUTED_KEYS = ("expr", "type", "format")
HINT_KEYS = ("field", "note")
SCRUB_KEYS = ("keep", "remove")
APPROVED_KEYS = ("by", "on", "template_sha256")
PROVENANCE_KEYS = ("source", "licence", "attribution", "share_scope")

_NULLS = ("", "~", "null", "Null", "NULL")

#: Overlay type may replace a template-derived type only along these edges
#: (DESIGN.md §7.2). Name-suffix and default types count as ``text``.
_COMPATIBLE: dict[FieldType, frozenset[FieldType]] = {
    FieldType.TEXT: frozenset(
        {
            FieldType.TEXT,
            FieldType.TEXT_BLOCK,
            FieldType.EMAIL,
            FieldType.DATE,
            FieldType.NUMBER,
            FieldType.MONEY,
            FieldType.CHOICE,
        }
    ),
    FieldType.NUMBER: frozenset({FieldType.NUMBER, FieldType.MONEY}),
    FieldType.MONEY: frozenset({FieldType.MONEY, FieldType.NUMBER}),
    FieldType.DATE: frozenset({FieldType.DATE}),
    FieldType.BOOLEAN: frozenset({FieldType.BOOLEAN}),
    FieldType.LIST: frozenset({FieldType.LIST}),
    FieldType.CHOICE: frozenset({FieldType.CHOICE}),
    FieldType.TEXT_BLOCK: frozenset({FieldType.TEXT_BLOCK, FieldType.TEXT}),
    FieldType.EMAIL: frozenset({FieldType.EMAIL, FieldType.TEXT}),
}
#: Types the template fixes by how it uses a name; never relaxed.
_STRUCTURAL = frozenset({FieldType.BOOLEAN, FieldType.LIST, FieldType.CHOICE})


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def load_overlay(path: Path) -> tuple[Overlay, list[Finding]]:
    """YAML -> Overlay. OVL001 for unknown keys/bad values, OVL006 for
    structure keys, OVL012 for a schema other than 3. Locations carry YAML lines.
    A plain-string computed value becomes ``OverlayComputed(expr=...)``.

    Never raises for content problems: a file that is not valid YAML gives an
    empty ``Overlay()`` and one OVL001 with the line.
    """
    path = Path(path)
    try:
        text = path.read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        f = make(
            "OVL001",
            location=_loc(path.name, 1),
            detail=f"the file is not UTF-8 text ({exc.reason})",
        )
        return Overlay(), [f]
    return parse_overlay(text, file=path.name)


def parse_overlay(
    text: str, *, file: str = OVERLAY_FILE
) -> tuple[Overlay, list[Finding]]:
    """:func:`load_overlay` on text (used by ``author enrich`` bodies and tests)."""
    loader = _Loader(text, file)
    overlay = loader.overlay()
    overlay.lines = loader.all_lines()
    return overlay, loader.findings


class _Loader:
    def __init__(self, text: str, file: str) -> None:
        self.text = text
        self.file = file
        self.findings: list[Finding] = []
        self.lines = _LineIndex(text)
        self.data: Any = None

    def all_lines(self) -> dict[str, int]:
        """Every key path of the loaded document -> its 1-based line."""
        out: dict[str, int] = {}

        def walk(node: Any, path: tuple) -> None:
            if isinstance(node, dict):
                items = [(str(k), v) for k, v in node.items()]
            elif isinstance(node, list):
                items = list(enumerate(node))
            else:
                return
            for key, value in items:
                sub = path + (key,)
                line = self.lines.line(sub)
                if line is not None:
                    out[_line_key(sub)] = line
                walk(value, sub)

        walk(self.data, ())
        return out

    # -- findings -------------------------------------------------------
    def loc(self, path: tuple) -> SourceLocation:
        return _loc(self.file, self.lines.line(path))

    def bad(self, path: tuple, detail: str) -> None:
        self.findings.append(
            make(
                "OVL001", location=self.loc(path), subject=_dotted(path), detail=detail
            )
        )

    def keys(self, data: dict, allowed: tuple[str, ...], path: tuple) -> dict:
        """Report OVL006/OVL001 for keys outside ``allowed``; return the rest."""
        kept = {}
        for key, value in data.items():
            key_s = str(key)
            if key_s in allowed:
                kept[key_s] = value
            elif key_s in STRUCTURE_KEYS:
                self.findings.append(
                    make(
                        "OVL006",
                        location=self.loc(path + (key_s,)),
                        subject=_dotted(path + (key_s,)),
                        key=_dotted(path + (key_s,)),
                    )
                )
            else:
                where = f" in {_dotted(path)}" if path else ""
                self.bad(
                    path + (key_s,),
                    f"unknown key `{key_s}`{where} (allowed: {', '.join(allowed)})",
                )
        return kept

    # -- scalar helpers -------------------------------------------------
    def mapping(self, value: Any, path: tuple) -> dict:
        if _is_null(value):
            return {}
        if isinstance(value, dict):
            return value
        self.bad(path, f"`{_dotted(path)}` must be a mapping")
        return {}

    def seq(self, value: Any, path: tuple) -> list:
        if _is_null(value):
            return []
        if isinstance(value, list):
            return value
        self.bad(path, f"`{_dotted(path)}` must be a list")
        return []

    def text_(self, value: Any, path: tuple) -> str | None:
        if _is_null(value):
            return None
        if isinstance(value, str):
            return value
        self.bad(path, f"`{_dotted(path)}` must be text")
        return None

    def strlist(self, value: Any, path: tuple) -> list[str]:
        if _is_null(value):
            return []
        if isinstance(value, str):
            return [value]
        if isinstance(value, list) and all(isinstance(v, str) for v in value):
            return list(value)
        self.bad(path, f"`{_dotted(path)}` must be a list of names")
        return []

    def bool_(self, value: Any, path: tuple) -> bool | None:
        if _is_null(value):
            return None
        try:
            return yamlio.to_bool(value, where=_dotted(path))
        except OverlayInvalid as exc:
            self.bad(path, str(exc))
            return None

    def int_(self, value: Any, path: tuple) -> int | None:
        if _is_null(value):
            return None
        try:
            return yamlio.to_int(value, where=_dotted(path))
        except OverlayInvalid as exc:
            self.bad(path, str(exc))
            return None

    def enum(self, value: Any, path: tuple, allowed: tuple[str, ...]) -> str | None:
        s = self.text_(value, path)
        if s is None:
            return None
        if s not in allowed:
            self.bad(
                path, f"`{_dotted(path)}` is '{s}'; use one of {', '.join(allowed)}"
            )
            return None
        return s

    # -- document -------------------------------------------------------
    def overlay(self) -> Overlay:
        from coquill_engine.errors import DuplicateKey

        try:
            data = yamlio.load(self.text)
            self.data = data
        except DuplicateKey as exc:  # OVL015: the pack does not compile
            self.findings.append(
                make(
                    "OVL015",
                    location=_loc(self.file, exc.line),
                    key=exc.key,
                    line=exc.line,
                )
            )
            return Overlay()
        except Exception as exc:  # noqa: BLE001 - yaml.YAMLError without importing yaml
            mark = getattr(exc, "problem_mark", None) or getattr(
                exc, "context_mark", None
            )
            line = mark.line + 1 if mark is not None else None
            problem = getattr(exc, "problem", None) or str(exc).splitlines()[0]
            self.findings.append(
                make(
                    "OVL001",
                    location=_loc(self.file, line),
                    detail=f"not valid YAML ({problem})",
                )
            )
            return Overlay()
        if _is_null(data):
            self.bad((), "the file is empty; it needs at least `coquill: 3`")
            return Overlay()
        if not isinstance(data, dict):
            self.bad((), "the top level must be a mapping of keys")
            return Overlay()
        d = self.keys(data, TOP_KEYS, ())
        ov = Overlay()
        ov.coquill = self.schema(d)
        ov.meta = self.meta(self.mapping(d.get("meta"), ("meta",)))
        ov.naming = self.text_(d.get("naming"), ("naming",))
        review = self.enum(d.get("review"), ("review",), ("required", "none"))
        ov.review = review or "none"
        ov.fields = self.fields(self.mapping(d.get("fields"), ("fields",)), ("fields",))
        ov.groups = self.groups(d.get("groups"))
        ov.rules = self.rules(d.get("rules"))
        ov.computed = self.computed(d.get("computed"))
        ov.hints = self.hints(d.get("hints"))
        ov.scrub = self.scrub(d.get("scrub"))
        return ov

    def schema(self, d: dict) -> int:
        if "coquill" not in d:
            self.bad(
                ("coquill",), "`coquill: 3` (the overlay schema version) is missing"
            )
            return SCHEMA_VERSION
        raw = d["coquill"]
        if raw == str(SCHEMA_VERSION):
            return SCHEMA_VERSION
        self.findings.append(
            make(
                "OVL012",
                location=self.loc(("coquill",)),
                subject="coquill",
                found=raw if isinstance(raw, str) else type(raw).__name__,
            )
        )
        if isinstance(raw, str) and raw.isascii() and raw.isdigit():
            return int(raw)
        return SCHEMA_VERSION

    def meta(self, data: dict) -> OverlayMeta:
        p = ("meta",)
        d = self.keys(data, META_KEYS, p)
        m = OverlayMeta()
        m.display_name = self.text_(d.get("display_name"), p + ("display_name",))
        m.description = self.text_(d.get("description"), p + ("description",))
        m.aliases = self.strlist(d.get("aliases"), p + ("aliases",))
        m.category = self.enum(
            d.get("category"), p + ("category",), ("legal", "general")
        )
        m.locale = self.text_(d.get("locale"), p + ("locale",)) or SUPPORTED_LOCALE
        m.timezone = self.text_(d.get("timezone"), p + ("timezone",))
        m.version = self.text_(d.get("version"), p + ("version",))
        status = self.enum(
            d.get("status"), p + ("status",), tuple(s.value for s in TemplateStatus)
        )
        m.status = TemplateStatus(status) if status else TemplateStatus.DRAFT
        if not _is_null(d.get("approved")):
            m.approved = self.approved(self.mapping(d["approved"], p + ("approved",)))
        if not _is_null(d.get("provenance")):
            m.provenance = self.provenance(
                self.mapping(d["provenance"], p + ("provenance",))
            )
        return m

    def approved(self, data: dict) -> Approval | None:
        p = ("meta", "approved")
        d = self.keys(data, APPROVED_KEYS, p)
        values = {k: self.text_(d.get(k), p + (k,)) for k in APPROVED_KEYS}
        missing = [k for k, v in values.items() if not v]
        if missing:
            self.bad(p, f"`meta.approved` needs {', '.join(missing)}")
            return None
        try:
            dt.date.fromisoformat(values["on"])
        except ValueError:
            self.bad(
                p + ("on",),
                f"`meta.approved.on` is '{values['on']}'; write the date as YYYY-MM-DD",
            )
            return None
        return Approval(
            by=values["by"], on=values["on"], template_sha256=values["template_sha256"]
        )

    def provenance(self, data: dict) -> PackProvenance | None:
        p = ("meta", "provenance")
        d = self.keys(data, PROVENANCE_KEYS, p)
        source = self.text_(d.get("source"), p + ("source",))
        if not source:
            self.bad(p, "`meta.provenance` needs source")
            return None
        scope = self.enum(
            d.get("share_scope"), p + ("share_scope",), ("private", "firm", "public")
        )
        return PackProvenance(
            source=source,
            licence=self.text_(d.get("licence"), p + ("licence",)),
            attribution=self.text_(d.get("attribution"), p + ("attribution",)),
            share_scope=scope or "private",
        )

    def fields(
        self, data: dict, path: tuple, *, item: bool = False
    ) -> dict[str, OverlayField]:
        out: dict[str, OverlayField] = {}
        for name, value in data.items():
            fp = path + (name,)
            out[name] = self.field(self.mapping(value, fp), fp, item=item)
        return out

    def field(self, data: dict, p: tuple, *, item: bool) -> OverlayField:
        d = self.keys(data, FIELD_KEYS, p)
        f = OverlayField()
        for key in ("label", "ask", "help", "example", "format", "currency"):
            setattr(f, key, self.text_(d.get(key), p + (key,)))
        ftype = self.enum(
            d.get("type"), p + ("type",), tuple(t.value for t in FieldType)
        )
        f.type = FieldType(ftype) if ftype else None
        f.required = self.bool_(d.get("required"), p + ("required",))
        f.multiline = self.bool_(d.get("multiline"), p + ("multiline",))
        f.may_stay_pending = self.bool_(
            d.get("may_stay_pending"), p + ("may_stay_pending",)
        )
        if f.may_stay_pending:  # still read, so old overlays load; no effect now
            self.findings.append(
                make(
                    "OVL014",
                    location=self.loc(p + ("may_stay_pending",)),
                    subject=_dotted(p),
                    key="may_stay_pending",
                    name=_dotted(p),
                    detail="a final render is always refused while a value is pending",
                )
            )
        f.display = self.enum(d.get("display"), p + ("display",), ("key", "label"))
        f.min_items = self.int_(d.get("min_items"), p + ("min_items",))
        f.max_items = self.int_(d.get("max_items"), p + ("max_items",))
        if "default" in d:
            raw = d["default"]
            if isinstance(raw, (dict, list)):
                self.bad(p + ("default",), f"`{_dotted(p)}.default` must be one value")
            elif not _is_null(raw):
                f.default = raw  # raw text; parsed against the type in merge()
        f.choices = self.choices(self.mapping(d.get("choices"), p + ("choices",)), p)
        if "fields" in d:
            if item:
                self.bad(
                    p + ("fields",), "a list inside a list is not supported in 4.0"
                )
            else:
                sub = self.mapping(d["fields"], p + ("fields",))
                f.fields = self.fields(sub, p + ("fields",), item=True)
        return f

    def choices(self, data: dict, p: tuple) -> dict[str, OverlayChoice]:
        out: dict[str, OverlayChoice] = {}
        for key, value in data.items():
            cp = p + ("choices", key)
            if isinstance(value, str) and not _is_null(value):
                out[key] = OverlayChoice(label=value)
                continue
            d = self.keys(self.mapping(value, cp), CHOICE_KEYS, cp)
            out[key] = OverlayChoice(
                label=self.text_(d.get("label"), cp + ("label",)),
                help=self.text_(d.get("help"), cp + ("help",)),
            )
        return out

    def groups(self, value: Any) -> list[OverlayGroup]:
        out = []
        for i, item in enumerate(self.seq(value, ("groups",))):
            gp = ("groups", i)
            d = self.keys(self.mapping(item, gp), GROUP_KEYS, gp)
            gid = self.text_(d.get("id"), gp + ("id",))
            if not gid:
                if d or isinstance(item, dict):
                    self.bad(gp, f"group {i + 1} needs an id")
                continue
            title = self.text_(d.get("title"), gp + ("title",))
            out.append(
                OverlayGroup(
                    id=gid,
                    title=title or _pretty(gid),
                    fields=self.strlist(d.get("fields"), gp + ("fields",)),
                )
            )
        return out

    def rules(self, value: Any) -> list[OverlayRule]:
        out: list[OverlayRule] = []
        seen: set[str] = set()
        for i, item in enumerate(self.seq(value, ("rules",))):
            rp = ("rules", i)
            d = self.keys(self.mapping(item, rp), RULE_KEYS, rp)
            rid = self.text_(d.get("id"), rp + ("id",)) or f"rule{i + 1}"
            check = self.text_(d.get("check"), rp + ("check",))
            message = self.text_(d.get("message"), rp + ("message",))
            if not check or not message:
                missing = [
                    k for k, v in (("check", check), ("message", message)) if not v
                ]
                self.bad(rp, f"rule {rid} needs {' and '.join(missing)}")
                continue
            if rid in seen:
                self.bad(rp + ("id",), f"rule id {rid} is used twice")
                continue
            seen.add(rid)
            sev = self.enum(
                d.get("severity"), rp + ("severity",), ("error", "warning", "escalate")
            )
            out.append(
                OverlayRule(
                    id=rid,
                    check=check,
                    message=message,
                    severity=Severity(sev) if sev else Severity.ERROR,
                    when=self.text_(d.get("when"), rp + ("when",)),
                    fields=self.strlist(d.get("fields"), rp + ("fields",)),
                )
            )
        return out

    def computed(self, value: Any) -> dict[str, OverlayComputed]:
        out: dict[str, OverlayComputed] = {}
        for name, item in self.mapping(value, ("computed",)).items():
            cp = ("computed", name)
            if isinstance(item, str) and not _is_null(item):
                out[name] = OverlayComputed(expr=item)
                continue
            d = self.keys(self.mapping(item, cp), COMPUTED_KEYS, cp)
            expr = self.text_(d.get("expr"), cp + ("expr",))
            if not expr:
                self.bad(cp, f"computed value {name} needs expr")
                continue
            ctype = self.enum(
                d.get("type"), cp + ("type",), tuple(t.value for t in FieldType)
            )
            out[name] = OverlayComputed(
                expr=expr,
                type=FieldType(ctype) if ctype else None,
                format=self.text_(d.get("format"), cp + ("format",)),
            )
        return out

    def hints(self, value: Any) -> list[OverlayHint]:
        out = []
        for i, item in enumerate(self.seq(value, ("hints",))):
            hp = ("hints", i)
            d = self.keys(self.mapping(item, hp), HINT_KEYS, hp)
            fname = self.text_(d.get("field"), hp + ("field",))
            note = self.text_(d.get("note"), hp + ("note",))
            if not fname or not note:
                self.bad(hp, "a hint needs field and note")
                continue
            out.append(OverlayHint(field=fname, note=note))
        return out

    def scrub(self, value: Any) -> OverlayScrub:
        d = self.keys(self.mapping(value, ("scrub",)), SCRUB_KEYS, ("scrub",))
        return OverlayScrub(
            keep=self.strlist(d.get("keep"), ("scrub", "keep")),
            remove=self.strlist(d.get("remove"), ("scrub", "remove")),
        )


class _LineIndex:
    """Find the 1-based line of a key path in YAML text by scanning.

    Path parts are keys (str) or list indexes (int). Handles block mappings,
    block sequences and keys inside flow mappings on one line. When a part is
    not found, the line of the deepest part found is returned.
    """

    def __init__(self, text: str) -> None:
        self.rows = text.splitlines()

    def line(self, path: tuple) -> int | None:
        if not path:
            return 1 if self.rows else None
        start, indent, found = 0, -1, None
        for part in path:
            hit = self._find(part, start, indent)
            if hit is None:
                return found
            row, col = hit
            found = row + 1
            start, indent = row, col
            if isinstance(part, str) and self._flow(row, part):
                # Later parts sit on the same line, inside the flow mapping.
                for rest in path[path.index(part) + 1 :]:
                    if isinstance(rest, str) and not re.search(
                        r"[{,\s]" + re.escape(rest) + r"\s*:", self.rows[row]
                    ):
                        break
                return found
        return found

    def _flow(self, row: int, key: str) -> bool:
        m = re.search(re.escape(key) + r"\s*:\s*[{\[]", self.rows[row])
        return bool(m)

    def _find(self, part: Any, start: int, indent: int) -> tuple[int, int] | None:
        rows = self.rows
        first = start + 1 if indent >= 0 else 0
        if isinstance(part, int):
            count = -1
            for r in range(first, len(rows)):
                text = rows[r]
                stripped = text.lstrip()
                if not stripped or stripped.startswith("#"):
                    continue
                col = len(text) - len(stripped)
                if col <= indent and not stripped.startswith("-"):
                    return None
                if stripped.startswith("- ") or stripped == "-":
                    count += 1
                    if count == part:
                        return r, col
            return None
        key = re.escape(str(part))
        block = re.compile(r"^(\s*)(?:-\s+)?[\"']?" + key + r"[\"']?\s*:(\s|$)")
        flow = re.compile(r"[{,]\s*[\"']?" + key + r"[\"']?\s*:")
        if indent >= 0 and start < len(rows) and flow.search(rows[start]):
            return start, indent
        for r in range(first, len(rows)):
            text = rows[r]
            stripped = text.lstrip()
            if not stripped or stripped.startswith("#"):
                continue
            col = len(text) - len(stripped)
            if indent >= 0 and col <= indent and not stripped.startswith("-"):
                return None
            m = block.match(text)
            if m and len(m.group(1)) > indent:
                return r, len(m.group(1))
        return None


# ---------------------------------------------------------------------------
# Dumping
# ---------------------------------------------------------------------------


def dump_overlay(overlay: Overlay) -> str:
    """YAML text in a stable key order (used by migrate, adopt, enrich).

    Keys follow DESIGN.md §7.1; unset values are left out, so
    ``parse_overlay(dump_overlay(o))`` gives back ``o``.
    """
    doc: dict[str, Any] = {"coquill": str(overlay.coquill)}
    meta = _dump_meta(overlay.meta)
    if meta:
        doc["meta"] = meta
    if overlay.naming:
        doc["naming"] = overlay.naming
    if overlay.review != "none":
        doc["review"] = overlay.review
    if overlay.fields:
        doc["fields"] = {k: _dump_field(v) for k, v in overlay.fields.items()}
    if overlay.groups:
        doc["groups"] = [
            {"id": g.id, "title": g.title, "fields": list(g.fields)}
            for g in overlay.groups
        ]
    if overlay.rules:
        doc["rules"] = [_dump_rule(r) for r in overlay.rules]
    if overlay.computed:
        doc["computed"] = {
            k: (
                c.expr
                if c.type is None and c.format is None
                else _compact(
                    {
                        "expr": c.expr,
                        "type": c.type.value if c.type else None,
                        "format": c.format,
                    }
                )
            )
            for k, c in overlay.computed.items()
        }
    if overlay.hints:
        doc["hints"] = [{"field": h.field, "note": h.note} for h in overlay.hints]
    if overlay.scrub.keep or overlay.scrub.remove:
        doc["scrub"] = {
            "keep": list(overlay.scrub.keep),
            "remove": list(overlay.scrub.remove),
        }
    return yamlio.dump(doc)


def _dump_meta(m: OverlayMeta) -> dict[str, Any]:
    out: dict[str, Any] = _compact(
        {
            "display_name": m.display_name,
            "description": m.description,
            "aliases": list(m.aliases) or None,
            "category": m.category,
            "locale": m.locale if m.locale != SUPPORTED_LOCALE else None,
            "timezone": m.timezone,
            "version": m.version,
            "status": m.status.value if m.status is not TemplateStatus.DRAFT else None,
        }
    )
    if m.approved:
        out["approved"] = {
            "by": m.approved.by,
            "on": m.approved.on,
            "template_sha256": m.approved.template_sha256,
        }
    if m.provenance:
        p = m.provenance
        out["provenance"] = _compact(
            {
                "source": p.source,
                "licence": p.licence,
                "attribution": p.attribution,
                "share_scope": p.share_scope,
            }
        )
    return out


def _dump_field(f: OverlayField) -> dict[str, Any]:
    out = _compact(
        {
            "label": f.label,
            "ask": f.ask,
            "help": f.help,
            "example": f.example,
            "type": f.type.value if f.type else None,
            "required": _b(f.required),
            "default": None if f.default is None else _scalar(f.default),
            "format": f.format,
            "currency": f.currency,
            "display": f.display,
            "multiline": _b(f.multiline),
            "may_stay_pending": _b(f.may_stay_pending),
            "min_items": None if f.min_items is None else str(f.min_items),
            "max_items": None if f.max_items is None else str(f.max_items),
        }
    )
    if f.choices:
        out["choices"] = {
            k: _compact({"label": c.label, "help": c.help})
            for k, c in f.choices.items()
        }
    if f.fields:
        out["fields"] = {k: _dump_field(v) for k, v in f.fields.items()}
    return out


def _dump_rule(r: OverlayRule) -> dict[str, Any]:
    out: dict[str, Any] = {"id": r.id, "check": r.check, "message": r.message}
    if r.severity is not Severity.ERROR:
        out["severity"] = r.severity.value
    if r.when:
        out["when"] = r.when
    if r.fields:
        out["fields"] = list(r.fields)
    return out


def _compact(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if v is not None}


def _b(v: bool | None) -> str | None:
    return None if v is None else ("true" if v else "false")


def _scalar(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


# ---------------------------------------------------------------------------
# Merge and drift
# ---------------------------------------------------------------------------


def merge(
    compiled: CompiledTemplate,
    overlay: Overlay | None,
    *,
    template_sha256: str,
    today: dt.date | None = None,
) -> list[Finding]:
    """Apply the overlay to the derived fields in place (DESIGN.md §4.3 and
    §7.2): wording, choices, defaults, formats, order, groups, rules, computed,
    naming, review, meta. Emits OVL002/003/004/005/007-011/013. Sets the
    effective status (``ready`` -> ``needs_review`` on hash mismatch).

    Choices: overlay keys are added with ``derived=False`` and labels/help
    applied; derived keys are never dropped. TPL013/TPL014 and the automatic
    ``other`` key are the compiler's, after merge. The findings are returned,
    not appended to ``compiled.findings``; the caller appends them. ``overlay=None`` (no ``coquill.yaml``) returns no findings
    and leaves the derived fields as they are, status ``draft``.

    ``today`` is used only to validate defaults (``parse_value``); callers
    should pass the job's or run's date. Without it, ``util.utc_now()``
    (which honours ``COQUILL_NOW``) gives the UTC date.
    """
    info = compiled.overlay
    if not info.display_name:
        info.display_name = _pretty(compiled.pack)
    if overlay is None:
        info.status = TemplateStatus.DRAFT
        info.declared_status = None
        info.approved_match = None
        info.review_required = False
        return []
    m = _Merger(compiled, overlay, template_sha256, today or _today())
    m.run()
    return m.findings


class _Merger:
    def __init__(
        self, compiled: CompiledTemplate, overlay: Overlay, sha: str, today: dt.date
    ) -> None:
        self.c = compiled
        self.o = overlay
        self.sha = sha
        self.today = today
        self.findings: list[Finding] = []
        self.file = compiled.overlay.file or OVERLAY_FILE
        self.stale: set[str] = set()

    def loc(self, path: tuple) -> SourceLocation:
        """The line of ``path`` in ``Overlay.lines``, else of its nearest parent."""
        for n in range(len(path), 0, -1):
            line = self.o.lines.get(_line_key(path[:n]))
            if line is not None:
                return _loc(self.file, line)
        return _loc(self.file, None)

    def add(self, code: str, *, path: tuple | None = None, location=None, **kw) -> None:
        if location is None and path is not None:
            location = self.loc(path)
        self.findings.append(make(code, location=location, **kw))

    def run(self) -> None:
        self.meta()
        names = set(self.c.fields)
        for name in sorted(self.c.fields):
            spec = self.c.fields[name]
            ofield = self.o.fields.get(name)
            if ofield is None:
                self.add("OVL002", location=_first_loc(spec), subject=name, name=name)
                continue
            self.field(spec, ofield, ("fields", name), name)
        for name in self.o.fields:
            if name not in names:
                self.stale_name(name, ("fields", name))
        self.groups()
        self.hints()
        self.c.scrub_keep = list(self.o.scrub.keep)
        self.c.scrub_remove = list(self.o.scrub.remove)
        self.computed()
        self.rules()
        self.naming()

    def stale_name(self, name: str, path: tuple) -> None:
        if name in self.stale:
            return
        self.stale.add(name)
        self.add("OVL003", path=path, subject=name, name=name)

    # -- meta and status ------------------------------------------------
    def meta(self) -> None:
        info, m = self.c.overlay, self.o.meta
        info.schema = self.o.coquill
        if m.display_name:
            info.display_name = m.display_name
        info.description = m.description
        info.aliases = list(m.aliases)
        info.category = m.category
        info.locale = m.locale
        info.timezone = m.timezone
        info.version = m.version
        info.review_required = self.o.review == "required"
        info.declared_status = m.status
        info.approved_by = m.approved.by if m.approved else None
        info.approved_on = m.approved.on if m.approved else None
        status = m.status
        if m.approved is None:
            info.approved_match = None
            if status is TemplateStatus.READY:
                self.add("OVL013", path=("meta", "status"), subject="meta.status")
                status = TemplateStatus.DRAFT
        else:
            match = (
                m.approved.template_sha256.strip().lower() == (self.sha or "").lower()
            )
            info.approved_match = match
            if not match and status is TemplateStatus.READY:
                self.add(
                    "OVL005",
                    path=("meta", "approved", "template_sha256"),
                    subject="meta.approved",
                    approved=m.approved.template_sha256,
                    actual=self.sha,
                )
                status = TemplateStatus.NEEDS_REVIEW
        info.status = status
        if m.locale != SUPPORTED_LOCALE:
            self.add(
                "OVL011",
                path=("meta", "locale"),
                subject="meta.locale",
                locale=m.locale,
            )
        self.c.naming = self.o.naming

    # -- fields ---------------------------------------------------------
    def field(self, spec: FieldSpec, of: OverlayField, path: tuple, name: str) -> None:
        spec.enriched = True
        if of.type is not None:
            if of.type is spec.type:
                spec.type_source = "overlay"
            elif _compatible(spec, of.type):
                spec.type = of.type
                spec.type_source = "overlay"
            else:
                self.add(
                    "OVL004",
                    path=path + ("type",),
                    subject=name,
                    name=name,
                    declared=of.type.value,
                    derived=spec.type.value,
                )
        if of.choices:
            if spec.type is not FieldType.CHOICE:
                if _compatible(spec, FieldType.CHOICE) and of.type in (
                    None,
                    FieldType.CHOICE,
                ):
                    spec.type = FieldType.CHOICE
                    spec.type_source = "overlay"
                else:
                    self.add(
                        "OVL004",
                        path=path + ("choices",),
                        subject=name,
                        name=name,
                        declared="choice",
                        derived=spec.type.value,
                    )
            if spec.type is FieldType.CHOICE:
                self.choices(spec, of)
        if of.label:
            spec.label = of.label
            if not of.ask:
                spec.ask = derived_ask(spec.label, spec.type)
        for attr in ("ask", "help", "example", "format", "currency", "display"):
            value = getattr(of, attr)
            if value is not None:
                setattr(spec, attr, value)
        if of.multiline is not None:
            spec.multiline = of.multiline
        if of.may_stay_pending is not None:
            spec.may_stay_pending = of.may_stay_pending
        if of.default is not None:
            self.default(spec, of.default, path, name)
        if of.required is not None:
            spec.required = of.required
        elif spec.type is FieldType.BOOLEAN and spec.default is not None:
            spec.required = False
        if spec.type is FieldType.LIST:
            if of.min_items is not None:
                spec.min_items = of.min_items
            if of.max_items is not None:
                spec.max_items = of.max_items
            for iname in sorted(spec.item_fields):
                ispec = spec.item_fields[iname]
                iof = of.fields.get(iname)
                full = f"{name}.{iname}"
                if iof is None:
                    self.add(
                        "OVL002", location=_first_loc(ispec), subject=full, name=full
                    )
                else:
                    self.field(ispec, iof, path + ("fields", iname), full)
            for iname in of.fields:
                if iname not in spec.item_fields:
                    self.stale_name(f"{name}.{iname}", path + ("fields", iname))
        else:
            for key in ("min_items", "max_items"):
                if getattr(of, key) is not None:
                    self.add(
                        "OVL001",
                        path=path + (key,),
                        subject=name,
                        detail=f"`{key}` applies only to lists; `{name}` is {spec.type.value}",
                    )
            for iname in of.fields:
                self.stale_name(f"{name}.{iname}", path + ("fields", iname))

    def choices(self, spec: FieldSpec, of: OverlayField) -> None:
        """Overlay keys first (in overlay order), then the remaining derived
        keys. Derived keys are never dropped. TPL013/TPL014 and the automatic
        ``other`` key belong to the compiler, after merge (agreed with A2)."""
        existing = {c.key: c for c in spec.choices}
        merged: list[ChoiceSpec] = []
        for key, oc in of.choices.items():
            c = existing.pop(key, None)
            if c is None:
                c = ChoiceSpec(key=key, label=oc.label or _pretty(key), derived=False)
            elif oc.label:
                c.label = oc.label
            if oc.help is not None:
                c.help = oc.help
            merged.append(c)
        merged.extend(existing.values())
        spec.choices = merged

    def default(self, spec: FieldSpec, raw: Any, path: tuple, name: str) -> None:
        text = raw if isinstance(raw, str) else _scalar(raw)
        loc = path + ("default",)
        if spec.type is FieldType.LIST:
            self.add(
                "OVL010",
                path=loc,
                subject=name,
                name=name,
                value=text,
                type="list",
                detail="a list takes no default",
            )
            return
        from coquill_engine.values import parse as vparse

        try:
            res = vparse.parse_value(spec, text, today=self.today)
        except NotImplementedYet:
            # values.parse not built yet (wave 1): keep the text unvalidated.
            spec.default, spec.default_source = text, "overlay"
            return
        if res.status == "ok":
            value = res.value
            if spec.type is FieldType.DATE and text.strip().lower() == "today":
                value = "today"  # FieldSpec.default keeps the token, resolved per job
            spec.default, spec.default_source = value, "overlay"
            return
        detail = res.reason or res.status
        if res.status == "confirm":
            detail = f"ambiguous ({detail}); write it unambiguously"
        self.add(
            "OVL010",
            path=loc,
            subject=name,
            name=name,
            value=text,
            type=spec.type.value,
            detail=detail,
        )

    # -- groups, order, hints -------------------------------------------
    def groups(self) -> None:
        if not self.o.groups:
            return
        groups: list[GroupSpec] = []
        placed: list[str] = []
        for i, g in enumerate(self.o.groups):
            members = []
            for j, fname in enumerate(g.fields):
                if fname in self.c.fields:
                    if fname not in placed:
                        members.append(fname)
                        placed.append(fname)
                else:
                    self.stale_name(fname, ("groups", i, "fields"))
            groups.append(GroupSpec(id=g.id, title=g.title, fields=members))
            for fname in members:
                self.c.fields[fname].group = g.id
        doc_order = self.c.order or sorted(
            self.c.fields, key=lambda n: (self.c.fields[n].order, n)
        )
        rest = [n for n in doc_order if n not in placed]
        rest += sorted(n for n in self.c.fields if n not in placed and n not in rest)
        for n in rest:
            self.c.fields[n].group = None
        self.c.groups = groups
        self.c.order = placed + rest
        for i, n in enumerate(self.c.order):
            self.c.fields[n].order = i

    def hints(self) -> None:
        out = []
        for i, h in enumerate(self.o.hints):
            if h.field not in self.c.fields:
                self.stale_name(h.field, ("hints", i, "field"))
                continue
            out.append({"field": h.field, "note": h.note})
        self.c.hints = out

    # -- expressions ----------------------------------------------------
    def parse(
        self, src: str, path: tuple, where: str, known: set[str], *, arith: bool = False
    ) -> ExprRef | None:
        from coquill_engine.expr import model

        try:
            e = model.parse(src, allow_arith=arith)
            ref = model.ref(e)
        except NotImplementedYet:
            return ExprRef(src=src.strip(), names=[])
        except model.UnsupportedExpression as exc:
            self.add(
                "OVL007",
                path=path,
                subject=where,
                where=where,
                expr=src,
                detail=exc.construct,
            )
            return None
        except Exception as exc:  # noqa: BLE001 - Jinja syntax errors
            msg = getattr(exc, "message", None) or str(exc)
            self.add(
                "OVL007", path=path, subject=where, where=where, expr=src, detail=msg
            )
            return None
        ok = True
        for n in ref.names:
            root = n.split(".", 1)[0]
            if root not in known:
                self.add("OVL008", path=path, subject=where, where=where, name=root)
                ok = False
        return ref if ok else None

    def computed(self) -> None:
        known = set(self.c.fields)
        out: dict[str, ComputedSpec] = {}
        for name, oc in self.o.computed.items():
            path = ("computed", name)
            if name in self.c.fields:
                self.add("OVL009", path=path, subject=name, name=name)
                continue
            ref = self.parse(oc.expr, path, f"computed {name}", known, arith=True)
            known.add(name)
            if ref is not None:
                out[name] = ComputedSpec(
                    name=name, expr=ref, type=oc.type, format=oc.format
                )
        self.c.computed = out

    def rules(self) -> None:
        known = set(self.c.fields) | set(self.c.computed)
        out: list[RuleSpec] = []
        for i, r in enumerate(self.o.rules):
            path = ("rules", i)
            where = f"rule {r.id}"
            check = self.parse(r.check, path + ("check",), where, known)
            when = None
            if r.when is not None:
                when = self.parse(r.when, path + ("when",), where, known)
                if when is None:
                    continue
            bad = [f for f in r.fields if f not in known]
            for f in bad:
                self.add(
                    "OVL008",
                    path=path + ("fields",),
                    subject=where,
                    where=where,
                    name=f,
                )
            if check is None or bad:
                continue
            out.append(
                RuleSpec(
                    id=r.id,
                    check=check,
                    message=r.message,
                    severity=r.severity,
                    when=when,
                    fields=list(r.fields),
                )
            )
        self.c.rules = out

    def naming(self) -> None:
        src = self.o.naming
        if not src:
            return
        known = set(self.c.fields) | set(self.c.computed)
        if "{%" in src:
            self.add(
                "OVL007",
                path=("naming",),
                subject="naming",
                where="naming",
                expr=src,
                detail="only {{ ... }} is allowed in a naming pattern",
            )
            self.c.naming = None
            return
        for part in re.findall(r"\{\{(.*?)\}\}", src, flags=re.S):
            if self.parse(part.strip(), ("naming",), "naming", known) is None:
                self.c.naming = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def derived_ask(label: str, ftype: FieldType) -> str:
    """The derived question for a label (DESIGN.md §4.3)."""
    if ftype is FieldType.BOOLEAN:
        return f"{label}?"
    if ftype is FieldType.LIST:
        return f"Add a {label.lower()}?"
    return f"What is the {label.lower()}?"


def _compatible(spec: FieldSpec, target: FieldType) -> bool:
    base = spec.type
    if spec.type_source in ("name_suffix", "default") and base not in _STRUCTURAL:
        return target is base or target in _COMPATIBLE[FieldType.TEXT]
    return target in _COMPATIBLE.get(base, frozenset({base}))


def _first_loc(spec: FieldSpec) -> SourceLocation | None:
    return spec.occurrences[0].location if spec.occurrences else None


def _loc(file: str, line: int | None) -> SourceLocation:
    return SourceLocation(part=file, story=Story.OVERLAY, line=line)


def _is_null(value: Any) -> bool:
    return value is None or (isinstance(value, str) and value in _NULLS)


def _dotted(path: tuple) -> str:
    out = ""
    for p in path:
        out += f"[{p}]" if isinstance(p, int) else (f".{p}" if out else str(p))
    return out


def _pretty(key: str) -> str:
    words = key.replace("_", " ").strip()
    return words[:1].upper() + words[1:] if words else key


def _line_key(path: tuple) -> str:
    return ".".join(str(p) for p in path)


def _today() -> dt.date:
    """Default for :func:`merge`'s ``today``: the engine clock (R8)."""
    from coquill_engine import util

    return util.utc_now().date()
