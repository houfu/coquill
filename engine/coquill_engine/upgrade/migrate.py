"""``migrate``: v2 ``config.yaml`` -> ``coquill.yaml`` (ENG-11). Owner: WP-K.

Preserves v3 output by default: v2 ``date``/``number``/``email`` fields become
``text`` (v3 printed what the user typed) with a note suggesting the typed
form; ``--typed`` keeps the types. ``question`` -> ``ask``, ``format_hint`` ->
``help``, ``choices`` -> choices, groups -> groups (``condition`` dropped:
structure), loop groups -> list ``fields``, ``len(x) >= n`` validation ->
``min_items``, other validation -> rules when expressible, else a note.
Never deletes config.yaml; refuses to overwrite an existing coquill.yaml.

As built:

* The template is compiled (no overlay, no cache: a dry run writes nothing)
  so migration knows which names are fields, which are loop item fields and
  which types v4 would infer. A field v4 would type from its name alone
  (``*_date``, ``*_amount``, ``*_email``) also becomes ``text`` by default,
  because v3 printed it as typed; this is what "preserves v3 output" needs.
* ``default: "today"`` cannot be kept on a ``text`` field (it would print the
  word); it is dropped with a note unless ``--typed``.
* A name the template does not use is dropped with a note (it would be
  OVL003). Groups keep only names the template uses.
* v2 ``category`` is free text; v4 knows ``legal`` and ``general``: a
  contract/agreement/legal category becomes ``legal``.
* The overlay is checked with ``template.overlay.parse_overlay`` before it is
  returned; an error there is a bug in this module (InternalError).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

#: v2 types v3 printed verbatim; they become text unless --typed.
_PRINTED_AS_TYPED = {"date", "number", "email", "phone"}
_V4_TYPES = {
    "text": "text",
    "date": "date",
    "number": "number",
    "email": "email",
    "phone": "text",
    "boolean": "boolean",
    "choice": "choice",
}
_LEGAL = re.compile(r"\b(contracts?|agreements?|legal|nda|deeds?|leases?)\b", re.I)
_LEN_RULE = re.compile(r"^\s*len\(\s*(\w+)\s*\)\s*(>=|>)\s*(\d+)\s*$")
_DATE_HINT = {
    "DD/MM/YYYY": "dd/MM/yyyy",
    "D MMMM YYYY": "d MMMM yyyy",
    "YYYY-MM-DD": "yyyy-MM-dd",
}


def _s(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, str):
        v = v.strip()
        return v or None
    return str(v)


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return s or "group"


def _load_config(pack_dir: Path) -> dict:
    from coquill_engine import yamlio
    from coquill_engine.errors import FileMissing, OverlayInvalid

    cfg = pack_dir / "config.yaml"
    if not cfg.is_file():
        raise FileMissing(
            f"{pack_dir.name} has no config.yaml to migrate",
            hint="migrate converts a v2/v3 config.yaml; a pack without one needs "
            "no migration",
            details={"pack": pack_dir.name},
        )
    try:
        data = yamlio.load(cfg.read_text(encoding="utf-8-sig"))
    except Exception as exc:  # noqa: BLE001 - YAML errors carry the line
        raise OverlayInvalid(f"config.yaml is not valid YAML: {exc}") from None
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise OverlayInvalid("config.yaml must be a mapping")
    return data


def _template(pack_dir: Path) -> Path:
    from coquill_engine.errors import PackLayoutError, TemplateNotFound
    from coquill_engine.template.pack import choose_template

    if not pack_dir.is_dir():
        raise TemplateNotFound(f"no pack folder at {pack_dir}")
    template, findings = choose_template(pack_dir)
    if template is None:
        errors = [f for f in findings if f.severity.value == "error"]
        raise PackLayoutError(
            "; ".join(f.message for f in errors) or "no template in the pack",
            hint=errors[0].fix if errors else None,
            details={"pack": pack_dir.name, "codes": [f.code for f in errors]},
        )
    return template


def _compile(template: Path, pack: str):
    from coquill_engine.template.compiler import compile_source
    from coquill_engine.word import reader_for

    return compile_source(
        reader_for()(template), None, pack_name=pack, overlay_sha256=None
    )


class _Migration:
    def __init__(self, cfg: dict, compiled: Any, typed: bool) -> None:
        self.cfg = cfg
        self.compiled = compiled
        self.typed = typed
        self.notes: list[str] = []
        # item field name -> list field names that use it
        self.items: dict[str, list[str]] = {}
        for name, spec in compiled.fields.items():
            for sub in spec.item_fields:
                self.items.setdefault(sub, []).append(name)

    # -- one variable ---------------------------------------------------------
    def field(self, name: str, v: dict, spec: Any, where: str) -> dict:
        out: dict[str, Any] = {}
        v = v if isinstance(v, dict) else {}
        if _s(v.get("label")):
            out["label"] = _s(v.get("label"))
        if _s(v.get("question")):
            out["ask"] = _s(v.get("question"))
        desc, hint = _s(v.get("description")), _s(v.get("format_hint"))
        if desc and hint:
            out["help"] = f"{desc.rstrip('.')}. {hint}"
        elif desc or hint:
            out["help"] = desc or hint
        v2type = (_s(v.get("type")) or "").lower()
        derived = spec.type.value if spec is not None else None
        target = None
        if v2type:
            if v2type not in _V4_TYPES:
                self.notes.append(
                    f"{where}: v2 type {v2type!r} is unknown; left to the template"
                )
            elif v2type in _PRINTED_AS_TYPED and not self.typed:
                target = "text"
                if v2type != "phone":
                    self.notes.append(
                        f"{where}: v2 type {v2type} kept as text so output matches v3 "
                        f"(v3 printed what was typed); `migrate --typed` makes it "
                        f"{v2type}"
                    )
            else:
                target = _V4_TYPES[v2type]
        elif (
            not self.typed
            and spec is not None
            and spec.type_source in ("name_suffix", "default")
            and derived in ("date", "money", "number", "email")
        ):
            target = "text"
            self.notes.append(
                f"{where}: v4 would read it as {derived} from its name; kept as text "
                "so output matches v3"
            )
        if target and target != derived:
            out["type"] = target
        elif target == "text" and derived == "text" and spec is not None:
            pass
        effective = target or derived or "text"
        if v.get("required") is not None:
            out["required"] = "true" if _true(v.get("required")) else "false"
        default = v.get("default")
        if default is not None and _s(default) is not None:
            d = _s(default)
            if d.lower() == "today":
                if effective == "date":
                    out["default"] = "today"
                else:
                    self.notes.append(
                        f"{where}: default 'today' dropped: as text it would print "
                        "the word 'today' (`migrate --typed` keeps it as a date "
                        "default)"
                    )
            elif effective == "boolean":
                out["default"] = "true" if _true(default) else "false"
            else:
                out["default"] = d
        if effective == "date" and hint and hint.upper() in _DATE_HINT:
            out["format"] = _DATE_HINT[hint.upper()]
        choices = v.get("choices")
        if isinstance(choices, list) and choices:
            out["choices"] = {str(c): {} for c in choices if _s(c)}
            if spec is not None and spec.choices:
                known = {c.key for c in spec.choices if c.derived and c.key != "other"}
                declared = set(out["choices"])
                missing = sorted(known - declared)
                extra = sorted(declared - known)
                if missing:
                    self.notes.append(
                        f"{where}: the template tests {', '.join(missing)}, which "
                        "config.yaml does not list; kept as configured so lint "
                        "reports it (TPL013)"
                    )
                if known and extra:
                    self.notes.append(
                        f"{where}: choices {', '.join(extra)} are not tested by the "
                        "template (TPL014)"
                    )
        elif isinstance(choices, dict) and choices:
            out["choices"] = {
                str(k): ({"label": _s(c)} if _s(c) else {}) for k, c in choices.items()
            }
        if v.get("validation") is not None:
            self.notes.append(
                f"{where}: per-field validation {v.get('validation')!r} has no v4 "
                "equivalent; add a rule if it matters"
            )
        return out

    # -- the whole config -------------------------------------------------------
    def run(self) -> dict:
        cfg, compiled = self.cfg, self.compiled
        overlay: dict[str, Any] = {"coquill": "3"}
        meta_in = cfg.get("meta") if isinstance(cfg.get("meta"), dict) else {}
        meta: dict[str, Any] = {}
        if _s(meta_in.get("display_name")):
            meta["display_name"] = _s(meta_in.get("display_name"))
        if _s(meta_in.get("description")):
            meta["description"] = _s(meta_in.get("description"))
        cat = _s(meta_in.get("category"))
        if cat:
            meta["category"] = "legal" if _LEGAL.search(cat) else "general"
            if cat.lower() not in ("legal", "general"):
                self.notes.append(
                    f"meta.category {cat!r} became {meta['category']!r} (v4 knows "
                    "legal and general)"
                )
        for key in sorted(set(meta_in) - {"display_name", "description", "category"}):
            self.notes.append(f"meta.{key} has no v4 equivalent; dropped")
        if meta:
            overlay["meta"] = meta

        variables = cfg.get("variables")
        variables = variables if isinstance(variables, dict) else {}
        loops: dict[str, list[str]] = {}
        groups_in = cfg.get("groups") if isinstance(cfg.get("groups"), list) else []
        for g in groups_in:
            if isinstance(g, dict) and _s(g.get("loop")):
                subs = (
                    g.get("variables") if isinstance(g.get("variables"), list) else []
                )
                loops.setdefault(_s(g.get("loop")), []).extend(str(s) for s in subs)

        fields: dict[str, Any] = {}
        item_out: dict[str, dict[str, Any]] = {}
        for name, v in variables.items():
            name = str(name)
            if name in compiled.fields:
                spec = compiled.fields[name]
                f = self.field(name, v, spec, name)
                if f:
                    fields[name] = f
                continue
            owners = [
                l for l, subs in loops.items() if name in subs and l in compiled.fields
            ]
            owners = owners or self.items.get(name, [])
            placed = False
            for lst in owners:
                spec = compiled.fields[lst].item_fields.get(name)
                if spec is None:
                    continue
                f = self.field(name, v, spec, f"{lst}.{name}")
                if f:
                    item_out.setdefault(lst, {})[name] = f
                placed = True
            if not placed:
                self.notes.append(
                    f"{name}: the template does not use it; dropped (it would be "
                    "OVL003)"
                )
        # Fields v4 would type by name but v2 never mentioned (preserve output).
        if not self.typed:
            for name, spec in compiled.fields.items():
                if name not in variables:
                    f = self.field(name, {}, spec, name)
                    if f:
                        fields[name] = f
                for sub, sspec in spec.item_fields.items():
                    if sub not in (item_out.get(name) or {}) and sub not in variables:
                        f = self.field(sub, {}, sspec, f"{name}.{sub}")
                        if f:
                            item_out.setdefault(name, {})[sub] = f
        for lst, subs in item_out.items():
            fields.setdefault(lst, {})["fields"] = subs

        # validation: len(x) >= n -> min_items; comparisons -> rules
        rules: list[dict[str, Any]] = []
        vals = cfg.get("validation") if isinstance(cfg.get("validation"), list) else []
        for i, rule in enumerate(vals, 1):
            if not isinstance(rule, dict):
                continue
            expr, msg = _s(rule.get("rule")), _s(rule.get("message"))
            if not expr:
                continue
            m = _LEN_RULE.match(expr)
            if m and m.group(1) in compiled.fields:
                n = int(m.group(3)) + (1 if m.group(2) == ">" else 0)
                fields.setdefault(m.group(1), {})["min_items"] = str(n)
                continue
            rule_out = self.rule(expr, msg, i, fields)
            if rule_out is not None:
                rules.append(rule_out)

        # Field order in the overlay follows the template.
        order = list(compiled.fields)
        fields = {k: fields[k] for k in order if k in fields and fields[k]}
        if fields:
            overlay["fields"] = fields

        groups: list[dict[str, Any]] = []
        used = set()
        for g in groups_in:
            if not isinstance(g, dict):
                continue
            title = _s(g.get("name")) or _s(g.get("title"))
            if not title:
                continue
            if _s(g.get("condition")):
                self.notes.append(
                    f"group {title!r}: condition {g.get('condition')!r} dropped (the "
                    "template's own if-blocks decide what is asked)"
                )
            if _s(g.get("loop")):
                names = [_s(g.get("loop"))]
            else:
                names = [str(n) for n in (g.get("variables") or [])]
            names = [n for n in names if n in compiled.fields and n not in used]
            if not names:
                continue
            gid = _slug(title)
            while any(x["id"] == gid for x in groups):
                gid += "_2"
            used.update(names)
            groups.append({"id": gid, "title": title, "fields": names})
        if groups:
            overlay["groups"] = groups
        if rules:
            overlay["rules"] = rules
        for key in sorted(set(cfg) - {"meta", "variables", "groups", "validation"}):
            self.notes.append(f"{key}: no v4 equivalent; dropped")
        return overlay

    def rule(self, expr: str, msg: str | None, i: int, fields: dict) -> dict | None:
        from coquill_engine.expr import model

        try:
            parsed = model.parse(expr)
            names = sorted(model.names(parsed))
        except Exception as exc:  # noqa: BLE001 - UnsupportedExpression, syntax
            self.notes.append(
                f"validation {expr!r}: not expressible in v4 ({exc}); add a rule by hand"
            )
            return None
        unknown = [n for n in names if n not in self.compiled.fields]
        if unknown:
            self.notes.append(
                f"validation {expr!r}: names {', '.join(unknown)} the template does not "
                "use; dropped"
            )
            return None
        compares = bool(re.search(r"[<>]", expr))
        if compares:
            untyped = []
            for n in names:
                t = (fields.get(n) or {}).get("type") or self.compiled.fields[
                    n
                ].type.value
                if t == "text":
                    untyped.append(n)
            if untyped:
                self.notes.append(
                    f"validation {expr!r} dropped: {', '.join(untyped)} stay text to "
                    "match v3 output, and text cannot be compared in order "
                    "(`migrate --typed` keeps it as a rule)"
                )
                return None
        rid = f"rule_{i}"
        if (
            msg
            and re.search(r"or after|or before|at least|at most", msg)
            and re.search(r"(?<![<>=!])[<>](?!=)", expr)
        ):
            self.notes.append(
                f"validation {expr!r}: carried as written, but its message ({msg!r}) "
                "reads as an inclusive comparison and the check is strict; with "
                "equal values (e.g. two 'today' defaults) it fails. Use >= or <= "
                "if that is what was meant"
            )
        return {
            "id": rid,
            "check": expr,
            "message": msg or f"Check failed: {expr}",
            "severity": "error",
            "fields": names,
        }


def _true(v: Any) -> bool:
    return str(v).strip().lower() in ("true", "yes", "1", "on")


def migrate(pack_dir: Path, *, write: bool, typed: bool = False):
    """-> (overlay_yaml_text, notes: list[str])."""
    from coquill_engine import util, yamlio
    from coquill_engine.errors import InternalError, StateConflict
    from coquill_engine.schema.common import Severity
    from coquill_engine.template.overlay import parse_overlay

    pack_dir = Path(pack_dir)
    template = _template(pack_dir)  # refuses v3 Markdown/HTML packs (PCK003)
    target = pack_dir / "coquill.yaml"
    if target.exists():
        raise StateConflict(
            f"{pack_dir.name} already has coquill.yaml; migrate never overwrites it",
            hint="move coquill.yaml aside to migrate again, or edit it by hand",
            details={"pack": pack_dir.name},
        )
    cfg = _load_config(pack_dir)
    compiled = _compile(template, pack_dir.name)
    m = _Migration(cfg, compiled, typed)
    overlay = m.run()
    header = [
        "# Migrated from config.yaml by `coquill migrate`"
        + (" --typed" if typed else "")
        + ". config.yaml is left in place;",
        "# CoQuill v4 reads this file. Notes from the migration:",
    ] + [f"#  - {n}" for n in m.notes]
    text = "\n".join(header) + "\n" + yamlio.dump(overlay)
    _, findings = parse_overlay(text, file="coquill.yaml")
    errors = [f for f in findings if f.severity is Severity.ERROR]
    if errors:
        raise InternalError(
            "migrate produced an invalid overlay: "
            + "; ".join(f"{f.code} {f.message}" for f in errors)
        )
    if write:
        util.atomic_write(target, text.encode("utf-8"))
    return text, m.notes
