"""``explain`` (interview mode). Owner: WP-D.

``explain <job> <field>``. Payload ExplainResult. Exit 0 / 6.

A long choice list is paged so the response fits the budget: the last
``choices:`` entry says which options are shown, how many remain and the
exact call for the next page (``explain <job> <field>@<page>``).

What it says, and only that (interviewer rule 10: explain, never advise):
the author's help text; the clause the field appears in, read from the
template with every tag shown as ``[label]``; when the field is asked (its
``when`` in plain words); and the choices' labels. For a field that only
switches a clause (a gate), the clause is the text the switch controls.
Nothing here ranks or recommends an option.

The clause is read with zipfile + ElementTree from the pack's template
(stdlib; DESIGN.md §1 R3): the paragraph of the field's first printed
occurrence, or, for a gate, the paragraphs after its test up to the next
tag paragraph. Read-only: no lock, nothing saved.
"""

from __future__ import annotations

import argparse
import re

from coquill_engine.context import RunContext
from coquill_engine.schema.response import Response

CLAUSE_MAX = 400
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_TAG = re.compile(r"\{\{-?\s*(.*?)\s*-?\}\}", re.S)
_BLOCK = re.compile(r"\{%.*?%\}", re.S)
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)?")


def _paragraphs(template, part: str) -> list[str]:
    import xml.etree.ElementTree as ET
    import zipfile

    try:
        with zipfile.ZipFile(template) as z:
            root = ET.fromstring(z.read(part))
    except (OSError, KeyError, zipfile.BadZipFile, ET.ParseError):
        return []
    out = []
    for p in root.iter(f"{_W}p"):
        out.append("".join(t.text or "" for t in p.iter(f"{_W}t")))
    return out


def _labels(compiled) -> dict[str, str]:
    labels: dict[str, str] = {}
    for name, spec in compiled.fields.items():
        labels[name] = spec.label or name
        if spec.loop_var:
            for attr, ispec in spec.item_fields.items():
                labels[f"{spec.loop_var}.{attr}"] = ispec.label or attr
                labels[f"{name}.{attr}"] = ispec.label or attr
    return labels


def _show_tags(text: str, labels: dict[str, str]) -> str:
    def repl(m: re.Match) -> str:
        n = _NAME.match(m.group(1))
        name = n.group(0) if n else m.group(1)
        return f"[{labels.get(name, name)}]"

    text = _TAG.sub(repl, text)
    text = _BLOCK.sub("", text)
    return re.sub(r"\s+", " ", text).strip()


def _clause(pack, spec, labels: dict[str, str]) -> str | None:
    outputs = [o for o in spec.occurrences if o.kind == "output"]
    tests = [o for o in spec.occurrences if o.kind == "test"]
    if outputs:
        loc = outputs[0].location
        paras = _paragraphs(pack.template, loc.part)
        text = (
            paras[loc.paragraph]
            if loc.paragraph is not None and loc.paragraph < len(paras)
            else loc.excerpt or ""
        )
        out = _show_tags(text, labels)
    elif tests:
        loc = tests[0].location
        paras = _paragraphs(pack.template, loc.part)
        i = loc.paragraph
        taken: list[str] = []
        if i is not None and i < len(paras):
            own = _BLOCK.sub("", paras[i]).strip()
            if own:  # an inline {% if %}: the paragraph itself is the clause
                taken.append(paras[i])
            else:
                for text in paras[i + 1 :]:
                    if "{%" in text:
                        break
                    if text.strip():
                        taken.append(text)
        out = " / ".join(_show_tags(t, labels) for t in taken if _show_tags(t, labels))
        if out:
            out = "controls: " + out
    else:
        return None
    if not out:
        return None
    if len(out) > CLAUSE_MAX:
        out = out[: CLAUSE_MAX - 1] + "…"
    return out


def _find_spec(compiled, field: str):
    """``name``, ``list.attr`` or ``list[n].attr`` -> (path shown, spec, list spec)."""
    m = re.fullmatch(
        r"([A-Za-z_][A-Za-z0-9_]*)(?:\[(?:\+|-1|[0-9]+)\])?(?:\.([A-Za-z_][A-Za-z0-9_]*))?",
        field.strip(),
    )
    if m is None:
        return None
    name, attr = m.group(1), m.group(2)
    spec = compiled.fields.get(name)
    if spec is None:
        return None
    if attr is None:
        return name, spec, None
    ispec = spec.item_fields.get(attr)
    if ispec is None:
        return None
    return f"{name}.{attr}", ispec, spec


def _suggest(compiled, field: str) -> list[str]:
    import difflib

    names = list(compiled.fields)
    for name, spec in compiled.fields.items():
        names += [f"{name}.{a}" for a in spec.item_fields]
    return difflib.get_close_matches(field, names, n=3)


def list_items_text(spec) -> str:
    """For a list field (GEN-2): every item field with its type and whether it
    is required, the item limits, and the exact form for adding an item, so a
    whole item can be recorded from one message. Carried in ``help`` after the
    author's own text (``ExplainResult`` has no slot for it yet)."""
    parts = []
    for attr, ispec in spec.item_fields.items():
        bits = [ispec.type.value, "required" if ispec.required else "optional"]
        if ispec.choices:
            bits.append("choices " + "/".join(c.key for c in ispec.choices))
        parts.append(f"{attr} ({', '.join(bits)})")
    limits = f"at least {spec.min_items or (1 if spec.required else 0)} item(s)"
    if spec.max_items:
        limits += f", at most {spec.max_items}"
    attrs = list(spec.item_fields)
    add = f"{spec.name}[+].{attrs[0]}: <value>"
    if len(attrs) > 1:
        add += "".join(f" then {spec.name}[-1].{a}: <value>" for a in attrs[1:])
    return (
        f"Each item has: {'; '.join(parts)}. {limits}. "
        f"Add an item with one line per field: {add}."
    )


#: One page of a choice list: the ``choices:`` line stays under this many
#: bytes (about 500 estimated tokens), so ``explain`` fits the interview
#: budget whatever the field (the formatter never shrinks payload lines).
CHOICES_PAGE_BYTES = 1500
#: The author's help text is cut here with its length stated.
HELP_MAX = 600


def _split_page(field: str) -> tuple[str, int]:
    """``seat@3`` -> (``seat``, 3): page 3 of a long choice list. The CLI has
    no ``--page`` flag for ``explain`` (it is frozen), so the page rides on
    the field argument; a bad page number reads as page 1."""
    name, at, num = field.partition("@")
    if at and num.isdigit() and int(num) >= 1:
        return name, int(num)
    return (name if at else field), 1


def _choice_pages(every: list[str]) -> list[list[str]]:
    pages: list[list[str]] = [[]]
    size = 0
    for c in every:
        n = len(c.encode("utf-8")) + 3
        if pages[-1] and size + n > CHOICES_PAGE_BYTES:
            pages.append([])
            size = 0
        pages[-1].append(c)
        size += n
    return pages


def _choice_page(every: list[str], page: int, command: str) -> list[str]:
    """Page ``page`` of the choices; when there are more pages, a last entry
    states the exact count left and how to see them."""
    pages = _choice_pages(every)
    page = min(page, len(pages))
    shown = list(pages[page - 1])
    before = sum(len(p) for p in pages[: page - 1])
    after = len(every) - before - len(shown)
    if len(pages) > 1:
        note = f"page {page}/{len(pages)}: options {before + 1}-{before + len(shown)} of {len(every)}"
        if after:
            note += f"; {after} more: {command}@{page + 1}"
        shown.append(f"({note})")
    return shown


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine.commands.setvals import (
        compile_for_job,
        job_response,
        require_paths,
        today_str,
    )
    from coquill_engine.errors import FieldNotFound
    from coquill_engine.job import state, store
    from coquill_engine.schema.common import FieldType
    from coquill_engine.schema.response import ExplainResult

    paths = require_paths(ctx)
    job = store.load(paths, args.job)
    pack, compiled, changed = compile_for_job(paths, job)
    field_arg, page = _split_page(args.field)
    found = _find_spec(compiled, field_arg)
    if found is None:
        sugg = _suggest(compiled, field_arg)
        raise FieldNotFound(
            f"{job.job_id} has no field {field_arg}",
            hint=("did you mean " + ", ".join(sugg) + "?") if sugg else None,
            details={"suggestions": sugg},
        )
    path, spec, lspec = found
    labels = _labels(compiled)
    shown_when = None
    whens = [w for w in ((lspec.when if lspec else None), spec.when) if w is not None]
    if whens:
        from coquill_engine.expr.model import describe, parse

        parts = []
        for w in whens:
            try:
                loops = (
                    frozenset([lspec.loop_var])
                    if lspec and lspec.loop_var
                    else frozenset()
                )
                parts.append(describe(parse(w.src, loop_vars=loops), labels))
            except Exception:  # noqa: BLE001 - fall back to the canonical source
                parts.append(w.src)
        shown_when = " and ".join(parts)
    choices: list[str] = []
    if spec.type is FieldType.CHOICE:
        every = [
            f"{c.key} ({c.label})" if c.label and c.label != c.key else c.key
            for c in spec.choices
        ]
        choices = _choice_page(every, page, f"explain {job.job_id} {field_arg}")
    help_text = spec.help
    if help_text and len(help_text) > HELP_MAX:
        help_text = help_text[: HELP_MAX - 1] + f"… ({len(spec.help)} chars)"
    if spec.type is FieldType.LIST and spec.item_fields:
        items = list_items_text(spec)
        help_text = f"{help_text} {items}" if help_text else items
    payload = ExplainResult(
        field=path,
        label=spec.label or spec.name,
        help=help_text,
        clause=_clause(pack, spec, labels),
        shown_when=shown_when,
        choices=choices,
    )
    view = state.view(job, compiled, today=today_str(compiled))
    resp = job_response("explain", paths, job, view, asks=False, review=False)
    resp.hidden = []
    resp.payload = payload
    if changed is not None:
        resp.findings.append(changed)
    return resp
