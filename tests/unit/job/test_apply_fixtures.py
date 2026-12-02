"""Shared fixtures for WP-F tests (grammar, apply, state, turns, replays).

Not a test module: it builds real compiled templates with the real compiler
(``compile_source``) from paragraph text, the way ``tests/unit/template``
does, plus an in-memory job. Imported by the unit tests next to it and, by
path, by ``tests/replay/test_f_*``.
"""

from __future__ import annotations

import hashlib
import re

from coquill_engine.schema.common import Story
from coquill_engine.schema.job import JobFile
from coquill_engine.schema.reader import ParagraphFacts, PartSource, TemplateSource

NOW = "2026-12-01T01:30:00Z"  # 09:30 in Singapore
TODAY = "2026-12-01"
JOB_UID = "0123456789abcdef0123456789abcdef"

_BLOCK = re.compile(r"\{%(p|tr|tc)\s(.*?)%\}", re.S)

NDA_TEMPLATE = [
    "This agreement is made on {{ effective_date }} with {{ counterparty_name }}.",
    "The counterparty's address is {{ counterparty_address }}.",
    "Purpose: {{ purpose }}",
    "{%p if governing_law == 'singapore' %}",
    "Disputes go to arbitration seated in {{ seat_city }}.",
    "{%p endif %}",
    "{%p if include_non_solicit %}",
    "Neither party will solicit the other's staff.",
    "{%p endif %}",
    "{%p if not include_non_solicit %}",
    "Contact person: {{ contact_person }}",
    "{%p endif %}",
    "Term: {{ term_of_nda }}. Fee: {{ fee }}.",
    "{%p for m in milestones %}",
    "{{ m.title }} by {{ m.due_date }}",
    "{%p if m.kind == 'paid' %}",
    "Paid amount: {{ m.amount }}",
    "{%p endif %}",
    "{%p endfor %}",
    "Notes: {{ notes }}",
]

NDA_OVERLAY = """\
coquill: 3
meta:
  display_name: Test NDA
  status: ready
fields:
  effective_date: {type: date, default: today, label: Effective date, ask: "When does it take effect?"}
  counterparty_name: {label: Counterparty name, ask: "Who is the other party?"}
  counterparty_address: {label: Counterparty address}
  purpose: {type: text_block, label: Purpose}
  governing_law:
    label: Governing law
    ask: "Which law governs?"
    choices:
      singapore: {label: Singapore}
      england: {label: England}
  seat_city: {label: Seat city, ask: "Which city is the seat of arbitration?"}
  include_non_solicit: {type: boolean, label: Non-solicit, ask: "Include a non-solicit clause?"}
  contact_person: {label: Contact person}
  term_of_nda: {label: Term}
  fee: {type: money, currency: SGD, label: Fee}
  notes: {type: text_block, required: false, label: Notes}
  milestones:
    label: Milestone
    required: false
    fields:
      title: {label: Title}
      due_date: {type: date, label: Due date}
      kind:
        label: Kind
        choices:
          paid: {label: Paid}
          free: {label: Free}
      amount: {type: money, currency: SGD, label: Amount}
rules:
  - id: big_fee
    check: "fee < 1000000"
    message: "A fee of a million or more needs a partner's sign-off."
    severity: escalate
    fields: [fee]
"""


def part(paragraphs: list[str]) -> PartSource:
    lines, facts = [], []
    for i, raw in enumerate(paragraphs):
        m = _BLOCK.search(raw)
        if m:
            line = "{% " + m.group(2).strip() + " %}"
        else:
            esc = raw.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            line = f'<w:p><w:r><w:t xml:space="preserve">{esc}</w:t></w:r></w:p>'
            line = re.sub(
                r"\{[\{%].*?[\}%]\}",
                lambda mm: mm.group(0).replace("&lt;", "<").replace("&gt;", ">"),
                line,
            )
        lines.append(line)
        facts.append(ParagraphFacts(index=i, path=f"document/p{i}", raw_text=raw))
    return PartSource(
        part="word/document.xml",
        story=Story.BODY,
        text="\n".join(lines),
        rendered=True,
        paragraphs=facts,
    )


def compiled_for(paragraphs: list[str], overlay_text: str | None = None, name="nda"):
    from coquill_engine.template.compiler import compile_source
    from coquill_engine.template.overlay import parse_overlay

    p = part(paragraphs)
    src = TemplateSource(
        path="template.docx",
        sha256=hashlib.sha256(p.text.encode()).hexdigest(),
        parts=[p],
    )
    overlay = None
    if overlay_text is not None:
        overlay, _ = parse_overlay(overlay_text)
    return compile_source(src, overlay, pack_name=name, overlay_sha256="x")


_CACHE: dict = {}


def nda():
    """The NDA test template (compiled once per process)."""
    if "nda" not in _CACHE:
        _CACHE["nda"] = compiled_for(NDA_TEMPLATE, NDA_OVERLAY)
    return _CACHE["nda"]


def new_job(job_id: str = "nda_2026-12-01_01") -> JobFile:
    from coquill_engine.job import events
    from coquill_engine.job.setgrammar import terminator_for

    job = JobFile(
        job_id=job_id,
        job_uid=JOB_UID,
        terminator=terminator_for(JOB_UID),
        pack="nda",
        created_at=NOW,
        updated_at=NOW,
    )
    events.append(job, "job_created", at=NOW, job_id=job_id)
    return job


def body(text: str, *, require_turn: bool = True):
    from coquill_engine.job.setgrammar import decode, parse_body

    return parse_body(decode(text.encode("utf-8")), require_turn=require_turn)


def run_set(job, text: str, compiled=None):
    """decode + parse + check_turn + apply + record_turn, as ``set`` does."""
    from coquill_engine.job import turns
    from coquill_engine.job.apply import apply_body
    from coquill_engine.schema._base import to_jsonable

    compiled = compiled or nda()
    b = body(text)
    rec = turns.check_turn(job, b.turn, b.body_sha256)
    if rec is not None:
        return None, rec
    out = apply_body(job, compiled, b, now=NOW, today=TODAY)
    from coquill_engine.job.state import view

    v = view(job, compiled, today=TODAY)
    resp = {"state": v.status.value, "lines": to_jsonable(out.lines)}
    rec = turns.record_turn(
        job,
        b.turn,
        b.body_sha256,
        first_seq=out.first_seq,
        last_seq=out.last_seq,
        response=resp,
    )
    return out, rec


def state_of(job) -> dict:
    """Values, items and acks as plain data (for rebuild comparisons)."""
    from coquill_engine.schema._base import to_jsonable

    return to_jsonable({"scalars": job.scalars, "lists": job.lists, "acks": job.acks})


def by_path(out, path: str):
    return [r for r in out.lines if r.path == path]
