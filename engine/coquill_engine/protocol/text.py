"""Text-mode formatter. Owner: WP-D0. Stdlib only.

Grammar: DESIGN.md §10.2. Budget and shrink order: §10.5. The first line is
always ``state: <state>  mode: <mode>`` plus ``  job: <id>`` or
``  workspace: <id>`` when there is one. Payload lines (find candidates, the
resume card, doctor checks, an authoring stage report, ...) follow the
``notice:`` line and come before ``accepted:``.

Budgets apply to interview-mode responses (1,100 estimated tokens) and to the
resume card (400). Other responses (lint reports, authoring tables, doctor)
are printed in full: they are not interview turns.

Public:
  * :func:`format_text` -- what ``cli`` prints.
  * :func:`format_text_traced` -- the same, plus the shrink steps applied
    (tests and diagnostics).
  * :func:`card_plain` -- the plain-chat equivalent of a card (GEN-3).
  * :func:`budget_for` -- which budget a response is held to.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable

from coquill_engine.protocol import budget as B
from coquill_engine.schema.authoring import StageReport
from coquill_engine.schema.common import Mode, Severity
from coquill_engine.schema.lint import Finding, LintReport
from coquill_engine.schema.response import (
    BatchSummary,
    Card,
    DoctorReport,
    ExplainResult,
    AdaptReport,
    FindResult,
    IndexEntry,
    Response,
    ResumeCard,
    State,
    StatusList,
)

RULE_CODES = frozenset({"RUL001", "RUL002"})

#: The shrink steps of DESIGN.md §10.5, in order. Offers (help, cards, asks)
#: go before anything in the index; ``index_page`` is the last resort and
#: points at ``status <job> --fields 1``, never at a dead end.
SHRINK_STEPS: tuple[str, ...] = (
    "drop_help",  # 1: help, card descriptions; echoes shortened
    "drop_filled_types",  # 2
    "one_ask_one_card",  # 3
    "hidden_names",  # 4a
    "hidden_count",  # 4b
    "collapse_filled",  # 5
    "drop_cards",  # 6
    "drop_all_types",  # 7
    "press_line_caps",  # 8
    "accepted_count",  # 9
    "drop_asks",  # 10
    "index_page",  # last resort
)

_INDEX_HEAD = "fields (* required, = filled, ? pending, ~ confirm, - skipped): "
_SIGIL = {"filled": "=", "pending": "?", "confirm": "~", "skipped": "-"}


@dataclass
class _Knobs:
    echo: int = B.ECHO_MAX_CHARS
    echo_keep: int = B.ECHO_KEEP_CHARS
    help: int = B.HELP_MAX_CHARS
    filled_types: bool = True
    all_types: bool = True
    asks: int = B.MAX_ASKS
    cards: int = 1000
    card_desc: bool = True
    hidden: str = "full"  # full | names | count
    collapse_filled: bool = False
    rejected: int | None = None  # None = uncapped (unbudgeted responses)
    confirm: int | None = None
    gates: int | None = None
    findings: int | None = None
    changed: int | None = None
    gaps: int | None = None
    checks: int | None = None
    outputs: int | None = None
    listing: int | None = None  # status list rows per family
    accepted_count: bool = False
    index_limit: int | None = None
    applied: list[str] = field(default_factory=list)


def budget_for(resp: Response) -> int | None:
    """400 for a resume card, 1,900 for a review-table page (T2: "paged and
    bounded separately"), 1,100 for any other interview-mode response, None
    (no shrinking, no line caps) otherwise."""
    if isinstance(resp.payload, ResumeCard):
        return B.RESUME_CARD_BUDGET
    if resp.mode is Mode.INTERVIEW and resp.review is not None:
        return B.TABLE_PAGE_BUDGET
    if resp.mode is Mode.INTERVIEW:
        return B.INTERVIEW_BUDGET
    return None


def format_text(resp: Response) -> str:
    return format_text_traced(resp)[0]


def format_text_traced(
    resp: Response, budget: int | None = None
) -> tuple[str, list[str]]:
    """Render ``resp``; when it has a budget (``budget`` overrides
    :func:`budget_for`) apply the shrink steps in order until it fits.
    Returns (text, names of the steps applied)."""
    limit = budget if budget is not None else budget_for(resp)
    knobs = _Knobs()
    if limit is not None:
        knobs.rejected = B.MAX_REJECTED_LISTED
        knobs.confirm = B.MAX_CONFIRM_LISTED
        knobs.gates = B.MAX_GATE_LINES
        knobs.findings = B.MAX_FINDING_LINES
        knobs.changed = B.MAX_CHANGED_LISTED
        knobs.gaps = B.MAX_GAP_LISTED
        knobs.checks = B.MAX_CHECK_LISTED
        knobs.outputs = B.MAX_OUTPUT_LISTED
        knobs.listing = B.MAX_STATUS_LISTED
    text = _render(resp, knobs)
    if limit is None:
        return text, []
    for step in SHRINK_STEPS:
        if B.estimate_tokens(text) <= limit:
            break
        if step == "index_page":
            text = _truncate_index_to_fit(resp, knobs, limit)
        else:
            _STEP_ACTIONS[step](knobs)
            text = _render(resp, knobs)
        knobs.applied.append(step)
    return text, list(knobs.applied)


def _truncate_index_to_fit(resp: Response, knobs: _Knobs, limit: int) -> str:
    entries = len(resp.index.entries) if resp.index else 0
    lo, hi = 0, entries
    best = None
    while lo <= hi:  # largest index_limit that fits
        mid = (lo + hi) // 2
        knobs.index_limit = mid
        text = _render(resp, knobs)
        if B.estimate_tokens(text) <= limit:
            best, lo = (mid, text), mid + 1
        else:
            hi = mid - 1
    if best is None:
        knobs.index_limit = 0
        return _render(resp, knobs)
    knobs.index_limit = best[0]
    return best[1]


def _step(name: str) -> Callable[[Callable[[_Knobs], None]], Callable[[_Knobs], None]]:
    def deco(fn: Callable[[_Knobs], None]) -> Callable[[_Knobs], None]:
        _STEP_ACTIONS[name] = fn
        return fn

    return deco


_STEP_ACTIONS: dict[str, Callable[[_Knobs], None]] = {}


@_step("drop_help")
def _s1(k: _Knobs) -> None:
    k.echo = k.echo_keep = B.ECHO_PRESSED_CHARS
    k.help = 0
    k.card_desc = False


@_step("drop_filled_types")
def _s2(k: _Knobs) -> None:
    k.filled_types = False


@_step("one_ask_one_card")
def _s3(k: _Knobs) -> None:
    k.asks = 1
    k.cards = 1


@_step("hidden_names")
def _s4a(k: _Knobs) -> None:
    k.hidden = "names"


@_step("hidden_count")
def _s4b(k: _Knobs) -> None:
    k.hidden = "count"


@_step("collapse_filled")
def _s5(k: _Knobs) -> None:
    k.collapse_filled = True


@_step("drop_cards")
def _s6(k: _Knobs) -> None:
    k.cards = 0


@_step("drop_all_types")
def _s7(k: _Knobs) -> None:
    k.all_types = False


@_step("press_line_caps")
def _s8(k: _Knobs) -> None:
    k.rejected = B.MAX_REJECTED_PRESSED
    k.confirm = B.MAX_CONFIRM_PRESSED
    k.gates = B.MAX_GATE_PRESSED
    k.changed = B.MAX_CHANGED_PRESSED
    k.findings = B.MAX_FINDING_PRESSED
    k.gaps = B.MAX_GAP_PRESSED
    k.checks = B.MAX_CHECK_PRESSED
    k.outputs = B.MAX_OUTPUT_PRESSED
    k.listing = B.MAX_STATUS_PRESSED


@_step("accepted_count")
def _s9(k: _Knobs) -> None:
    k.accepted_count = True


@_step("drop_asks")
def _s10(k: _Knobs) -> None:
    k.asks = 0


# --------------------------------------------------------------------------
# rendering


def _more(n: int, resp: Response) -> str:
    where = f"status {resp.job}" if resp.job else "status"
    return f"+{n} more ({where})"


def _capped(items: list[Any], cap: int | None) -> tuple[list[Any], int]:
    if cap is None or len(items) <= cap:
        return items, 0
    return items[:cap], len(items) - cap


def _echo(text: str | None, k: _Knobs) -> str:
    return B.truncate(text or "", k.echo, k.echo_keep)


def _render(resp: Response, k: _Knobs) -> str:
    out: list[str] = []
    add = out.append

    head = f"state: {resp.state.value}  mode: {resp.mode.value}"
    if resp.job:
        head += f"  job: {resp.job}"
    elif resp.workspace:
        head += f"  workspace: {resp.workspace}"
    add(head)

    if resp.replayed:
        add("replayed: same turn sent again; no changes applied")
    if resp.notice:
        add(f"notice: {resp.notice}")

    _render_payload(resp, out, k)

    # accepted / confirm / rejected
    accepted = [r for r in resp.lines if r.status == "accepted"]
    confirms = [r for r in resp.lines if r.status == "confirm"]
    rejected = [r for r in resp.lines if r.status == "rejected"]
    if accepted:
        if k.accepted_count:
            add(f"accepted: {len(accepted)} values")
        else:
            parts = []
            for r in accepted:
                if r.display is not None and r.display != r.entered:
                    parts.append(f"{r.path}={_echo(r.display, k)}")
                else:
                    parts.append(r.path)
            add("accepted: " + "; ".join(parts))
    shown, more = _capped(confirms, k.confirm)
    for r in shown:
        line = f'confirm: {r.path} "{_echo(r.entered, k)}"'
        if r.display is not None:
            line += f" -> {_echo(r.display, k)}"
        line += f": {r.reason or 'needs confirming'}. Ask the user."
        add(line)
    if more:
        add(f"confirm: {_more(more, resp)}")
    shown, more = _capped(rejected, k.rejected)
    for r in shown:
        line = f"rejected: line {r.lineno} {r.path}: {r.reason or 'rejected'}"
        if r.suggestions:
            line += "; did you mean " + ", ".join(r.suggestions) + "?"
        add(line)
    if more:
        add(f"rejected: {_more(more, resp)}")

    shown, more = _capped(resp.changes, k.changed)
    for c in shown:
        add(
            f"changed: {c.path} {_echo(c.before, k) or '(none)'} -> {_echo(c.after, k) or '(none)'}"
        )
    if more:
        add(f"changed: {_more(more, resp)}")
    shown, more = _capped(resp.gates, k.gates)
    for g in shown:
        add(f"{g.kind}: {', '.join(g.fields)} (because {g.because})")
    if more:
        add(f"gates: {_more(more, resp)}")

    # In review the table replaces the index, hidden fields and asks (§10.2).
    in_review = resp.state is State.REVIEW
    if resp.index is not None and not in_review:
        add(_index_line(resp, k))
        if resp.index.pages > 1:
            add(f"fields page: {resp.index.page}/{resp.index.pages}")
            if resp.index.page < resp.index.pages and resp.job:
                add(f"more: status {resp.job} --fields {resp.index.page + 1}")
    if resp.hidden and not in_review:
        if k.hidden == "full":
            add(
                "hidden: " + ", ".join(f"{h.name} (when {h.gate})" for h in resp.hidden)
            )
        elif k.hidden == "names":
            add("hidden: " + ", ".join(h.name for h in resp.hidden))
        else:
            add(f"hidden: {len(resp.hidden)} fields behind gates")
    for a in [] if in_review else resp.asks[: k.asks]:
        bits = [a.field]
        bits.append(a.type or "text")
        if a.optional:
            bits.append("optional")
        if a.default:
            bits.append(f"default {_echo(a.default, k)}")
        if a.choices:
            bits.append(_choices(a.choices, a.field, resp))
        if a.help and k.help:
            bits.append("help: " + B.truncate(a.help, k.help))
        add(f'ask: "{a.question}" (' + ", ".join(bits) + ")")
    for c in resp.cards[: k.cards]:
        add("card: " + card_json(c, descriptions=k.card_desc))
    for h in resp.handoffs:
        line = f"handoff: {h.step}: {h.reason}"
        if h.path:
            line += f"; offer the host's {h.step.upper()} skill on {h.path}"
        add(line)

    rules = [f for f in resp.findings if f.code in RULE_CODES]
    others = [f for f in resp.findings if f.code not in RULE_CODES]
    shown, more = _capped(rules, k.findings)
    for f in shown:
        add(f"rules: {f.subject or f.code}: {f.message}")
    if more:
        add(f"rules: {_more(more, resp)}")

    if resp.progress is not None:
        p = resp.progress
        line = f"progress: {p.required_filled}/{p.required_total} required"
        if p.pending:
            line += f", {p.pending} pending"
        if p.confirm:
            line += f", {p.confirm} to confirm"
        add(line)

    if resp.review is not None:
        rv = resp.review
        what = "changed rows; relay as given" if rv.changed_only else "relay as given"
        add(f"review ({what}) page {rv.page}/{rv.pages}:")
        add("| Field | Value | Source |")
        add("|---|---|---|")
        for row in rv.rows:
            out.append(
                B.format_row(
                    row.label, row.value, B.source_cell(row.source, row.flag)
                ).rstrip("\n")
            )
        if rv.page < rv.pages and resp.job:
            add(f"more: status {resp.job} --table {rv.page + 1}")

    shown, more = _capped(resp.gaps, k.gaps)
    for g in shown:
        add(f"gaps: {g.field}: {g.reason}" + (f" ({g.detail})" if g.detail else ""))
    if more:
        add(f"gaps: {_more(more, resp)}")
    shown, more = _capped(resp.outputs, k.outputs)
    for o in shown:
        add(f"outputs: {o.kind} {o.path}" + (" (draft)" if o.draft else ""))
    if more:
        add(f"outputs: {_more(more, resp)}")
    shown, more = _capped(resp.checks, k.checks)
    for c in shown:
        add(f"checks: {c.name} {c.status}" + (f": {c.detail}" if c.detail else ""))
    if more:
        add(f"checks: {_more(more, resp)}")

    shown, more = _capped(others, k.findings)
    for f in shown:
        add(_finding_line(f))
    if more:
        add(f"warning: {_more(more, resp)}")

    if resp.error is not None:
        add(f"error: {resp.error.code}: {resp.error.message}")
        if resp.error.hint:
            add(f"hint: {resp.error.hint}")
        for g in resp.error.details.get("gaps", []) or []:
            if isinstance(g, dict):
                add(f"gaps: {g.get('field')}: {g.get('reason')}")
    if resp.deliver:
        add(f"deliver: {resp.deliver}")
    if resp.footer is not None and resp.footer.next_turn is not None:
        line = f"next: !turn {resp.footer.next_turn} · end the body with !end"
        if resp.footer.terminator:
            line += f" · terminator {resp.footer.terminator}"
        add(line)
    return "\n".join(out) + "\n"


def _finding_line(f: Finding) -> str:
    key = {Severity.ERROR: "error", Severity.NOTE: "note"}.get(f.severity, "warning")
    where = f" {f.location.short()}" if f.location is not None else ""
    return f"{key}: {f.code}{where}: {f.message}"


def _entry(e: IndexEntry, k: _Knobs) -> str:
    filled = e.mark == "filled"
    show_type = k.all_types and (k.filled_types or not filled)
    s = e.name
    if show_type and e.type:
        s += f":{e.type}"
    if e.items is not None:
        s += f"[{e.items}]"
    if e.item_fields:
        s += "{" + ",".join(e.item_fields) + "}"
    return s + _SIGIL.get(e.mark, "") + ("*" if e.required else "")


def _index_line(resp: Response, k: _Knobs) -> str:
    idx = resp.index
    assert idx is not None
    entries = list(idx.entries)
    collapsed = idx.collapsed_filled
    if k.collapse_filled:
        keep = [e for e in entries if e.mark != "filled"]
        collapsed += len(entries) - len(keep)
        entries = keep
    tail: list[str] = []
    if k.index_limit is not None and len(entries) > k.index_limit:
        dropped = len(entries) - k.index_limit
        entries = entries[: k.index_limit]
        where = f"status {resp.job} --fields 1" if resp.job else "status"
        tail.append(f"+{dropped} more fields ({where} lists them all)")
    if collapsed:
        where = f"status {resp.job}" if resp.job else "status"
        tail.append(f"+{collapsed} filled ({where} lists them)")
    return _INDEX_HEAD + " | ".join([_entry(e, k) for e in entries] + tail)


def _choices(keys: list[str], fieldname: str, resp: Response) -> str:
    """``choices: a | b | ...``; more than ASK_CHOICES_LISTED keys end with a
    count, and a choice too big for a card points at ``explain`` for labels."""
    shown = keys[: B.ASK_CHOICES_LISTED]
    text = "choices: " + " | ".join(shown)
    extra = []
    if len(keys) > len(shown):
        extra.append(f"+{len(keys) - len(shown)} more")
    if len(keys) > B.CARD_MAX_OPTIONS:
        job = resp.job or "<job>"
        extra.append(f"labels and help: explain {job} {fieldname}")
    return text + (f" ({'; '.join(extra)})" if extra else "")


def index_pages(
    entries: list[IndexEntry], budget: int = B.FIELDS_PAGE_BUDGET
) -> list[list[IndexEntry]]:
    """Split the whole index, in order, into pages whose rendered entries fit
    ``budget`` estimated tokens (``status <job> --fields N``). Always at least
    one page."""
    k = _Knobs()
    pages: list[list[IndexEntry]] = [[]]
    used = B.estimate_tokens(_INDEX_HEAD)
    for e in entries:
        cost = B.estimate_tokens(_entry(e, k) + " | ")
        if pages[-1] and used + cost > budget:
            pages.append([])
            used = B.estimate_tokens(_INDEX_HEAD)
        pages[-1].append(e)
        used += cost
    return pages


# --------------------------------------------------------------------------
# cards (GEN-3)


def card_json(card: Card, *, descriptions: bool = True) -> str:
    """Compact one-line JSON for the ``card:`` line. Under budget pressure
    the option descriptions are dropped first (shrink step 1)."""
    body: dict[str, Any] = {"kind": card.kind}
    if card.field:
        body["field"] = card.field
    body["question"] = card.question
    body["header"] = card.header
    opts = []
    for o in card.options:
        d: dict[str, Any] = {"label": o.label, "value": o.value}
        if o.description and descriptions:
            d["description"] = o.description
        opts.append(d)
    body["options"] = opts
    body["multi"] = card.multi
    return json.dumps(body, ensure_ascii=False, separators=(",", ":"))


def card_plain(card: Card) -> str:
    """The same question for plain chat, when the host has no question card:
    header, question, then one line per option with its value and
    description, and how to answer."""
    lines = [f"{card.header}: {card.question}"]
    for i, o in enumerate(card.options, 1):
        line = f"  {i}. {o.label} [{o.value}]"
        if o.description:
            line += f" — {o.description}"
        lines.append(line)
    lines.append("  (choose any that apply)" if card.multi else "  (choose one)")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# payloads


def _render_payload(resp: Response, out: list[str], k: _Knobs | None = None) -> None:
    p = resp.payload
    add = out.append
    if p is None:
        return
    if isinstance(p, FindResult):
        note = " (confirm with the user before starting)" if p.confirm else ""
        add(f"match: {p.match}{note}")
        for i, c in enumerate(p.candidates, 1):
            add(
                f'candidate: {i} {c.pack} "{c.display_name}" score {c.score:.2f} '
                f"status {c.status} ({c.reason})"
            )
        for f in p.files:
            ref = f"./{f.name}"
            if " " in ref:
                ref = f'"{ref}"'
            use = f"start {ref}" if f.kind == "template" else f"no tags: adapt {ref}"
            add(f"file: {f.name} ({f.kind}; {use})")
    elif isinstance(p, AdaptReport):
        add(f"adapted: {p.source} -> {p.template} (a draft; nobody approved it)")
        for line in p.changes:
            add(f"change: {line}")
        add("fields: " + " | ".join(p.fields))
        add(
            f"start: {p.template} (every other word stays as in {p.source}; "
            "outputs are _DRAFT until signed off)"
        )
    elif isinstance(p, StatusList):
        cap = k.listing if k is not None else None
        jobs = sorted(p.jobs, key=lambda j: j.last_activity, reverse=True)
        shown, more = _capped(jobs, cap)
        for j in shown:
            add(
                f"open: {j.job} {j.pack} {j.status} {j.progress} last {j.last_activity}"
                + (" stale" if j.stale else "")
            )
        if more:
            add(f"open: +{more} more (status <job> for each)")
        wss = sorted(p.workspaces, key=lambda w: w.last_activity, reverse=True)
        shown, more = _capped(wss, cap)
        for w in shown:
            add(
                f"workspace: {w.workspace} {w.stage} last {w.last_activity}"
                + (" stale" if w.stale else "")
            )
        if more:
            add(f"workspace: +{more} more (author status)")
        shown, more = _capped(list(p.damaged), cap)
        for d in shown:
            add(f"damaged: {d.path}: {d.reason}")
        if more:
            add(f"damaged: +{more} more (doctor)")
        if not p.jobs and not p.workspaces and not p.damaged:
            add("open: none")
    elif isinstance(p, ResumeCard):
        add(f"template: {p.template} ({p.template_status})")
        if p.unconfirmed:
            add("unconfirmed: " + ", ".join(p.unconfirmed))
        for e in p.last_events:
            add(f"recent: {e}")
        for r in p.reminder:
            add(f"reminder: {r}")
    elif isinstance(p, ExplainResult):
        add(f"field: {p.field} ({p.label})")
        if p.help:
            add(f"help: {p.help}")
        if p.clause:
            add(f"clause: {p.clause}")
        if p.shown_when:
            add(f"shown when: {p.shown_when}")
        if p.choices:
            add("choices: " + " | ".join(p.choices))
    elif isinstance(p, DoctorReport):
        add(f"folder: {p.folder}" + (f" ({p.root})" if p.root else ""))
        yn = {True: "yes", False: "no"}
        add(
            f"can: read word {yn[p.can_read_word]}, render {yn[p.can_render]}, "
            f"pdf {yn[p.can_pdf]}"
        )
        for c in p.checks:
            add(f"checks: {c.name} {c.status}" + (f": {c.detail}" if c.detail else ""))
    elif isinstance(p, BatchSummary):
        add(
            f"batch: {p.rows} rows, {p.rendered} rendered, {p.incomplete} incomplete, "
            f"{p.failed} failed"
        )
        if p.jobs:
            add("jobs: " + ", ".join(p.jobs))
    elif isinstance(p, LintReport):
        _lint(p, out)
    elif isinstance(p, list) and all(isinstance(x, LintReport) for x in p):
        for r in p:
            _lint(r, out)
    elif isinstance(p, StageReport):
        _stage(p, out)
    else:  # a replayed payload arrives as a dict
        add(
            "payload: "
            + json.dumps(p, ensure_ascii=False, separators=(",", ":"), default=str)
        )


def _lint(r: LintReport, out: list[str]) -> None:
    errors = sum(1 for f in r.findings if f.severity is Severity.ERROR)
    out.append(f"pack: {r.pack} ({len(r.findings)} findings, {errors} errors)")
    for f in r.findings:
        out.append(_finding_line(f))


def _stage(p: StageReport, out: list[str]) -> None:
    out.append(f"stage: {p.stage} ({p.status})")
    for s in p.summary:
        out.append(f"summary: {s}")
    if p.table:
        width = max(len(r) for r in p.table)
        head, *rows = p.table
        out.append("| " + " | ".join(B.table_cell(c) for c in head) + " |")
        out.append("|" + "---|" * width)
        for r in rows:
            out.append("| " + " | ".join(B.table_cell(c) for c in r) + " |")
    for q in p.open_questions:
        out.append(f"question: {q}")
    for f in p.files:
        out.append(f"files: {f}")


def format_error_minimal(
    code: str, message: str, hint: str | None, mode: str = "admin"
) -> str:
    """Used by cli.main when formatting itself fails or is not built yet."""
    lines = [f"state: error  mode: {mode}", f"error: {code}: {message}"]
    if hint:
        lines.append(f"hint: {hint}")
    return "\n".join(lines) + "\n"


__all__ = [
    "SHRINK_STEPS",
    "budget_for",
    "index_pages",
    "card_json",
    "card_plain",
    "format_error_minimal",
    "format_text",
    "format_text_traced",
]
