"""The text grammar of DESIGN.md §10.2: exact line order and labels for every
``state:``, no leaked long values, and cards equivalent to plain chat (GEN-3)."""

from __future__ import annotations

import json

import pytest

from coquill_engine.protocol import budget as B
from coquill_engine.protocol.text import card_json, card_plain, format_text
from coquill_engine.schema.authoring import StageReport
from coquill_engine.schema.common import Mode, Severity, SourceLocation, Story
from coquill_engine.schema.lint import Finding, LintReport
from coquill_engine.schema.response import (
    Ask,
    Card,
    CardOption,
    Change,
    CheckResult,
    ErrorInfo,
    FieldIndex,
    FindCandidate,
    FindResult,
    Footer,
    Gap,
    GateChange,
    Handoff,
    HiddenField,
    IndexEntry,
    LineResult,
    OutputInfo,
    Progress,
    Response,
    ReviewRow,
    ReviewTable,
    State,
)

JOB = "nda_2026-11-29_01"
SECRET = "S3CR3T-" + "x" * 3000  # a long value that must never print in full


def keys(text: str) -> list[str]:
    out = []
    for line in text.splitlines():
        if line.startswith("|"):
            out.append("|")
        else:
            out.append(line.split(":", 1)[0])
    return out


def collapse(ks: list[str]) -> list[str]:
    """Consecutive repeats of a key count once (``ask`` x2 -> ``ask``)."""
    out: list[str] = []
    for k in ks:
        if not out or out[-1] != k:
            out.append(k)
    return out


def _card():
    return Card(
        kind="choice",
        field="governing_law",
        question="Which law governs the agreement?",
        header="Law",
        options=[
            CardOption("Singapore", "singapore", "Courts of Singapore"),
            CardOption("England and Wales", "england"),
        ],
    )


def collecting() -> Response:
    return Response(
        state=State.COLLECTING,
        mode=Mode.INTERVIEW,
        command="set",
        job=JOB,
        replayed=True,
        notice="Answers pass through Claude; job files hold client information.",
        lines=[
            LineResult(
                2,
                "counterparty_name",
                "accepted",
                "Baker & Finch Energy LLP",
                "Baker & Finch Energy LLP",
            ),
            LineResult(3, "governing_law", "accepted", "Singapore", "singapore"),
            LineResult(4, "purpose", "accepted", SECRET, SECRET.lower()),
            LineResult(
                5,
                "milestones[1].due_date",
                "confirm",
                "5 December 2026",
                "5/12",
                "year assumed",
            ),
            LineResult(
                9,
                "counterparty_adress",
                "rejected",
                reason="unknown field",
                suggestions=["counterparty_address"],
            ),
        ],
        changes=[Change("purpose", "old purpose", SECRET)],
        gates=[
            GateChange("opened", ["seat_city"], "governing_law = singapore"),
            GateChange("closed", ["court_name"], "governing_law = singapore"),
        ],
        index=FieldIndex(
            entries=[
                IndexEntry("purpose", "", True, "filled"),
                IndexEntry("effective_date", "date", True, "missing"),
                IndexEntry("term_of_nda", "", True, "pending"),
                IndexEntry("governing_law", "choice", True, "filled"),
                IndexEntry("notes", "blk", False, "skipped"),
                IndexEntry("milestones", "list", True, "confirm", items=1),
                IndexEntry("remarks", "", False, "optional"),
            ]
        ),
        hidden=[HiddenField("ea_days", "seat == 'icc' and emergency_arbitrator")],
        asks=[
            Ask(
                "effective_date",
                "When does it take effect?",
                "date",
                default="29 November 2026",
            ),
            Ask("seat_city", "Which city is the seat?", "", help="h" * 500),
        ],
        cards=[_card()],
        handoffs=[Handoff("pdf", "LibreOffice not found", "output/nda/nda.docx")],
        findings=[
            Finding(
                "RUL001", Severity.WARNING, "Term looks long.", subject="term_check"
            )
        ],
        progress=Progress(4, 7, pending=1, confirm=1),
        footer=Footer(5, "COQUILL_END_7Q3F"),
    )


@pytest.mark.req("GEN-1", "GEN-3", "ENG-13")
def test_collecting_line_order_and_labels():
    text = format_text(collecting())
    assert collapse(keys(text)) == [
        "state",
        "replayed",
        "notice",
        "accepted",
        "confirm",
        "rejected",
        "changed",
        "opened",
        "closed",
        "fields (* required, = filled, ? pending, ~ confirm, - skipped)",
        "hidden",
        "ask",
        "card",
        "handoff",
        "rules",
        "progress",
        "next",
    ]
    lines = text.splitlines()
    assert lines[0] == f"state: collecting  mode: interview  job: {JOB}"
    assert (
        lines[-1]
        == "next: !turn 5 · end the body with !end · terminator COQUILL_END_7Q3F"
    )
    assert (
        "fields (* required, = filled, ? pending, ~ confirm, - skipped): purpose=* | effective_date:date* | term_of_nda?* | governing_law:choice=* | notes:blk- | milestones:list[1]~* | remarks"
        in text
    )
    assert "accepted: counterparty_name; governing_law=Singapore; purpose=" in text
    assert (
        'confirm: milestones[1].due_date "5/12" -> 5 December 2026: year assumed. Ask the user.'
        in text
    )
    assert (
        "rejected: line 9 counterparty_adress: unknown field; did you mean counterparty_address?"
        in text
    )
    assert "opened: seat_city (because governing_law = singapore)" in text
    assert "hidden: ea_days (when seat == 'icc' and emergency_arbitrator)" in text
    assert (
        'ask: "When does it take effect?" (effective_date, date, default 29 November 2026)'
        in text
    )
    assert "rules: term_check: Term looks long." in text
    assert "progress: 4/7 required, 1 pending, 1 to confirm" in text
    assert (
        "handoff: pdf: LibreOffice not found; offer the host's PDF skill on output/nda/nda.docx"
        in text
    )


@pytest.mark.req("ENG-13", "T2")
def test_long_values_and_help_never_leak():
    text = format_text(collecting())
    assert SECRET[: B.ECHO_KEEP_CHARS] in text
    assert SECRET[: B.ECHO_KEEP_CHARS + 1] not in text
    assert f"… ({len(SECRET)} chars)" in text
    assert "h" * (B.HELP_MAX_CHARS + 1) not in text
    # nothing printed for empty sections
    empty = Response(
        State.COLLECTING, Mode.INTERVIEW, "set", job=JOB, progress=Progress(0, 1)
    )
    assert keys(format_text(empty)) == ["state", "progress"]


@pytest.mark.req("GEN-4", "ENG-13")
def test_review_line_order_table_and_omissions():
    resp = collecting()
    resp.state = State.REVIEW
    resp.lines = resp.lines[:2]
    resp.changes = resp.gates = resp.handoffs = resp.findings = []
    resp.replayed, resp.notice = False, None
    resp.cards = [
        Card(
            "confirm",
            "Ready to create the document?",
            "Confirm",
            [
                CardOption("Create it", "finish"),
                CardOption("Change something", "change"),
            ],
        )
    ]
    resp.review = ReviewTable(
        rows=[
            ReviewRow("purpose", "Purpose", SECRET, "you"),
            ReviewRow("x", "Address", "1 Raffles | Place\n#20-01", "from letter.pdf"),
            ReviewRow(
                "y",
                "Effective date",
                "29 November 2026",
                "suggested by Claude",
                "confirm",
            ),
        ],
        page=1,
        pages=2,
    )
    resp.progress = Progress(7, 7)
    text = format_text(resp)
    assert collapse(keys(text)) == [
        "state",
        "accepted",
        "card",
        "progress",
        "review (relay as given) page 1/2",
        "|",
        "more",
        "next",
    ]
    assert "| Field | Value | Source |\n|---|---|---|" in text
    assert "| Address | 1 Raffles \\| Place / #20-01 | from letter.pdf |" in text
    assert (
        "| Effective date | 29 November 2026 | suggested by Claude, confirm |" in text
    )
    assert SECRET[: B.TABLE_VALUE_KEEP_CHARS + 1] not in text
    assert f"more: status {JOB} --table 2" in text
    # the index, hidden fields and asks are not printed in review
    assert "fields (" not in text and "hidden:" not in text and "ask:" not in text


@pytest.mark.req("ENG-13", "GEN-6")
def test_done_line_order():
    resp = Response(
        State.DONE,
        Mode.INTERVIEW,
        "finish",
        job=JOB,
        handoffs=[Handoff("pdf", "LibreOffice timed out", "output/x.docx")],
        outputs=[
            OutputInfo("docx", "output/nda/nda_DRAFT.docx", True),
            OutputInfo("txt", "output/nda/nda_DRAFT.txt", True),
        ],
        checks=[CheckResult("structure", "ok"), CheckResult("leftover_tags", "ok")],
        findings=[
            Finding("OVL005", Severity.WARNING, "Template changed after approval.")
        ],
        deliver="output/nda/nda.job.json",
    )
    text = format_text(resp)
    assert collapse(keys(text)) == [
        "state",
        "handoff",
        "outputs",
        "checks",
        "warning",
        "deliver",
    ]
    assert "outputs: docx output/nda/nda_DRAFT.docx (draft)" in text
    assert "warning: OVL005: Template changed after approval." in text


@pytest.mark.req("ENG-13")
def test_error_line_order():
    resp = Response(
        State.ERROR,
        Mode.INTERVIEW,
        "finish",
        exit_code=3,
        job=JOB,
        error=ErrorInfo(
            "E_INCOMPLETE",
            "2 required values missing",
            "Ask for them, then finish again.",
            {"gaps": [{"field": "purpose", "reason": "missing"}]},
        ),
        gaps=[Gap("term_of_nda", "pending", "client to confirm")],
    )
    text = format_text(resp)
    assert collapse(keys(text)) == ["state", "gaps", "error", "hint", "gaps"]
    assert text.splitlines()[0] == f"state: error  mode: interview  job: {JOB}"
    assert "gaps: term_of_nda: pending (client to confirm)" in text
    assert "error: E_INCOMPLETE: 2 required values missing" in text


@pytest.mark.req("ENG-13")
def test_cancelled_line_order():
    resp = Response(
        State.CANCELLED,
        Mode.INTERVIEW,
        "cancel",
        job=JOB,
        outputs=[OutputInfo("record_md", "output/nda/record.md")],
        deliver="output/nda/nda.job.json",
    )
    assert collapse(keys(format_text(resp))) == ["state", "outputs", "deliver"]


@pytest.mark.req("AUT-1", "ENG-13")
def test_authoring_line_order():
    resp = Response(
        State.AUTHORING,
        Mode.AUTHOR,
        "author decide",
        workspace="author/nda",
        payload=StageReport(
            stage="S3",
            status="open",
            summary=["12 rows, 2 unknown"],
            table=[
                ["Row", "Class", "Name"],
                ["R001", "variable", "supplier_name"],
                ["R002", "unknown", "a|b"],
            ],
            open_questions=["R002: designed option or negotiated out?"],
            files=["proposal.json"],
        ),
        findings=[
            Finding(
                "NAM001", Severity.WARNING, "`party1_name` names a party by position."
            )
        ],
    )
    text = format_text(resp)
    assert (
        text.splitlines()[0] == "state: authoring  mode: author  workspace: author/nda"
    )
    assert collapse(keys(text)) == [
        "state",
        "stage",
        "summary",
        "|",
        "question",
        "files",
        "warning",
    ]
    assert "| R002 | unknown | a\\|b |" in text


@pytest.mark.req("GEN-5", "ENG-13")
def test_info_line_order_find_and_lint():
    resp = Response(
        State.INFO,
        Mode.ADMIN,
        "find",
        payload=FindResult(
            "probable",
            True,
            [
                FindCandidate("nda", "Mutual NDA", 0.82, "ready", "alias: nda"),
                FindCandidate(
                    "consulting", "Consulting Agreement", 0.1, "draft", "word overlap"
                ),
            ],
        ),
    )
    text = format_text(resp)
    assert text.splitlines()[0] == "state: info  mode: admin"
    assert collapse(keys(text)) == ["state", "match", "candidate"]
    assert "match: probable (confirm with the user before starting)" in text
    assert 'candidate: 1 nda "Mutual NDA" score 0.82 status ready (alias: nda)' in text

    loc = SourceLocation("word/document.xml", Story.BODY, paragraph=12)
    lint = Response(
        State.INFO,
        Mode.ADMIN,
        "lint",
        payload=LintReport(
            "nda",
            None,
            None,
            [
                Finding(
                    "TPL013",
                    Severity.ERROR,
                    "`payment_method` tested against 'check'.",
                    loc,
                ),
            ]
            + [Finding("NAM003", Severity.NOTE, f"n{i}") for i in range(12)],
        ),
    )
    lt = format_text(lint)
    assert "error: TPL013 body ¶12: `payment_method` tested against 'check'." in lt
    assert (
        sum(1 for x in lt.splitlines() if x.startswith("note: NAM003")) == 12
    )  # unbudgeted: all shown


@pytest.mark.req("GEN-3")
def test_card_and_plain_chat_carry_the_same_information():
    card = _card()
    data = json.loads(card_json(card))
    plain = card_plain(card)
    assert data["question"] in plain and data["header"] in plain
    for opt in data["options"]:
        assert opt["label"] in plain and f"[{opt['value']}]" in plain
        if "description" in opt:
            assert opt["description"] in plain
    assert "(choose one)" in plain
    card.multi = True
    assert json.loads(card_json(card))[
        "multi"
    ] is True and "(choose any that apply)" in card_plain(card)
    # the card line in a response is exactly the JSON
    assert f"card: {card_json(_card())}" in format_text(collecting())
