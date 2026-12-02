"""Builders for protocol tests: an 80-field interview fixture as Response
objects (DESIGN.md §10.5), with worst cases selectable by keyword."""

from __future__ import annotations

import pytest

from coquill_engine.schema.common import Mode
from coquill_engine.schema.response import (
    Ask,
    Card,
    CardOption,
    Change,
    FieldIndex,
    Footer,
    GateChange,
    HiddenField,
    IndexEntry,
    LineResult,
    Progress,
    Response,
    State,
)

WORDS = (
    "consultant",
    "signatory",
    "governing",
    "registration",
    "confidentiality",
    "milestone",
    "counterparty",
    "arbitration",
    "jurisdiction",
    "liability",
)
TYPES = ("", "date", "", "money", "", "bool", "choice", "", "num", "")


def field_names(n: int = 80) -> list[str]:
    """Deterministic names averaging ~21 characters."""
    out = []
    for i in range(n):
        a, b = WORDS[i % len(WORDS)], WORDS[(i * 3 + 1) % len(WORDS)][:6]
        out.append(f"{a}_{b}_{i:02d}")
    return out


def build(
    *,
    filled: int = 0,
    rejected: int = 0,
    confirms: int = 0,
    accepted: int = 0,
    gate_fields: int = 0,
    hidden: int = 0,
    asks: int = 3,
    cards: int = 1,
    long_help: bool = False,
    value: str = "Baker & Finch Energy LLP",
    n: int = 80,
    card_options: int = 2,
) -> Response:
    names = field_names(n)
    entries = []
    for i, name in enumerate(names):
        entries.append(
            IndexEntry(
                name=name,
                type=TYPES[i % len(TYPES)],
                required=i % 7 != 0,
                mark="filled" if i < filled else ("missing" if i % 7 else "optional"),
            )
        )
    lines = []
    for i in range(accepted):
        lines.append(
            LineResult(i + 1, names[i], "accepted", display=value, entered=value)
        )
    for i in range(confirms):
        lines.append(
            LineResult(
                100 + i,
                names[i],
                "confirm",
                display="5 December 2026",
                entered="5/12",
                reason="read as day/month (en-SG); year assumed",
            )
        )
    for i in range(rejected):
        lines.append(
            LineResult(
                200 + i,
                f"counterparty_adress_{i:02d}",
                "rejected",
                reason="unknown field; this template has no field of that name",
                suggestions=[f"counterparty_address_{i:02d}", "counterparty_name_01"],
            )
        )
    gates = []
    if gate_fields:
        gates.append(
            GateChange("opened", names[:gate_fields], "governing_law = singapore")
        )
    return Response(
        state=State.COLLECTING,
        mode=Mode.INTERVIEW,
        command="set",
        job="consulting_agreement_2026-11-29_01",
        lines=lines,
        gates=gates,
        index=FieldIndex(entries=entries),
        hidden=[
            HiddenField(
                f"hidden_field_number_{i:02d}", "seat == 'icc' and emergency_arbitrator"
            )
            for i in range(hidden)
        ],
        asks=[
            Ask(
                field=names[filled + i] if filled + i < n else names[0],
                question="What is the purpose of the disclosure between the parties?",
                type="text",
                help=(
                    ("Explain the business reason. " * 20)
                    if long_help
                    else "One sentence."
                ),
            )
            for i in range(asks)
        ],
        cards=[
            Card(
                kind="choice",
                field="governing_law",
                question="Which law governs the agreement?",
                header="Law",
                options=[
                    CardOption("Singapore", "singapore", "Courts of Singapore"),
                    CardOption("England and Wales", "england", "Courts of England"),
                ]
                + [
                    CardOption(
                        f"Arbitration centre number {k} (regional)",
                        f"c{k:02d}",
                        f"Adds the model clause of centre {k} and its schedule of fees",
                    )
                    for k in range(3, card_options + 1)
                ],
            )
            for _ in range(cards)
        ],
        progress=Progress(filled, n - n // 7, pending=0, confirm=confirms),
        footer=Footer(next_turn=5, terminator="COQUILL_END_7Q3F"),
    )


@pytest.fixture
def build80():
    return build


@pytest.fixture
def change():
    return Change
