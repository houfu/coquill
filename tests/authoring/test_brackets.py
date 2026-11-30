"""Bracket shapes, words-and-figures pairs, execution blocks (AUT-3, report 14)."""

from __future__ import annotations

import pytest

from coquill_engine.authoring import brackets


def shapes(text):
    return [(s.kind, s.shape, s.text) for s in brackets.classify(text)]


def check_spans(text, signals):
    for s in signals:
        assert s.text == text[s.span[0] : s.span[1]], s


@pytest.mark.req("AUT-3")
@pytest.mark.parametrize(
    "text, expected",
    [
        ("dated [•] between", [("bracket", "blank", "[•]")]),
        ("dated [*] between", [("bracket", "blank", "[*]")]),
        (
            "for [insert name of Supplier]",
            [("bracket", "blank", "[insert name of Supplier]")],
        ),
        (
            "signed by [name of signatory]",
            [("bracket", "blank", "[name of signatory]")],
        ),
        ("on [start date].", [("bracket", "blank", "[start date]")]),
        ("in [____] days", [("bracket", "blank", "[____]")]),
        ("language shall be ________.", [("underscore_blank", "blank", "________")]),
        ("seat shall be [Singapore].", [("bracket", "default", "[Singapore]")]),
        ("for [30] days", [("bracket", "default", "[30]")]),
        ("shall be [one/three].", [("bracket", "alternatives", "[one/three]")]),
        (
            "[The Supplier shall maintain insurance throughout the term.]",
            [
                (
                    "bracket",
                    "optional",
                    "[The Supplier shall maintain insurance throughout the term.]",
                )
            ],
        ),
        (
            "[Drafting Note: delete if not needed.]",
            [("bracket", "drafting_note", "[Drafting Note: delete if not needed.]")],
        ),
        (
            "[Guidance: use the long form.]",
            [("bracket", "drafting_note", "[Guidance: use the long form.]")],
        ),
        (
            "Drafting note: check the cap.",
            [("drafting_note", "drafting_note", "Drafting note: check the cap.")],
        ),
    ],
)
def test_shapes(text, expected):
    assert shapes(text) == expected
    check_spans(text, brackets.classify(text))


@pytest.mark.req("AUT-3")
def test_alternatives_inside_a_word_and_adjacent_brackets():
    sig = brackets.classify("each member[s] and arbitrator(s)")
    assert [(s.shape, s.text, s.detail["options"]) for s in sig] == [
        ("alternatives", "[s]", ["member", "members"]),
        ("alternatives", "(s)", ["arbitrator", "arbitrators"]),
    ]
    sig = brackets.classify("consist of [a sole arbitrator] [three arbitrators].")
    assert [s.shape for s in sig] == ["alternatives", "alternatives"]
    assert sig[0].detail["group"] == sig[1].detail["group"]
    assert sig[0].detail["options"] == ["a sole arbitrator", "three arbitrators"]
    sig = brackets.classify("[the Supplier] or [the Customer]")
    assert {s.shape for s in sig} == {"alternatives"}


@pytest.mark.req("AUT-3")
def test_delete_as_appropriate_marks_the_choice():
    text = "Payment by [cheque/bank transfer] (delete as appropriate)."
    (s,) = brackets.classify(text)
    assert s.shape == "alternatives"
    a, b = s.detail["delete_as_appropriate"]
    assert text[a:b] == "delete as appropriate"
    (s,) = brackets.classify("[The Customer is a partnership] *delete as appropriate")
    assert s.shape == "optional"


@pytest.mark.req("AUT-3")
@pytest.mark.parametrize(
    "text, bracket",
    [
        ("Example Holdings v Sample Trading [2099] SGHC 999", "[2099]"),
        ("see [2099] 2 SLR 101", "[2099]"),
        ("at [12] of the judgment", "[12]"),
        ("the word [sic] appears", "[sic]"),
        ("“[t]he parties”", "[t]"),
        ("he said [emphasis added]", "[emphasis added]"),
        ("the clause […] continues", "[…]"),
    ],
)
def test_citations_and_editorial_brackets_are_excluded(text, bracket):
    sig = [s for s in brackets.classify(text) if s.text == bracket]
    assert len(sig) == 1 and sig[0].shape == "excluded"
    assert sig[0].detail["reason"] in ("citation", "editorial")


@pytest.mark.req("AUT-3")
def test_nested_and_unbalanced_brackets():
    text = "[The Supplier shall insure for [SGD 1,000,000] during the term.]"
    sig = brackets.classify(text)
    assert [(s.shape, s.detail["depth"]) for s in sig] == [
        ("optional", 0),
        ("default", 1),
    ]
    check_spans(text, sig)
    sig = brackets.classify("an open [bracket never closed")
    assert sig[0].shape == "unknown" and sig[0].detail["unbalanced"] is True


@pytest.mark.req("AUT-3")
def test_default_carries_a_footnote_marker():
    (s,) = brackets.classify("The seat shall be [Singapore].*")
    assert s.shape == "default"
    (s,) = brackets.classify("The seat shall be [Singapore]* only.")
    assert s.detail["footnote_marker"] == "*"


@pytest.mark.req("AUT-3")
def test_words_figures_pairs():
    text = (
        "pay SGD 48,000 (Singapore Dollars forty-eight thousand) within thirty (30) "
        "days, or 14 (fourteen) days, and Forty Five (46) is wrong"
    )
    sig = brackets.words_figures(text)
    check_spans(text, sig)
    got = [
        (
            s.detail["value"],
            s.detail["currency"],
            s.detail["order"],
            s.detail["consistent"],
        )
        for s in sig
    ]
    assert got == [
        (48000, "SGD", "figures_first", True),
        (30, None, "words_first", True),
        (14, None, "figures_first", True),
        (45, None, "words_first", False),
    ]
    assert brackets.words_figures("clause 30 (thirty days notice) of 2026") != []
    assert brackets.words_figures("see clause 4 (Payment)") == []
    assert brackets.words_to_number("one hundred and twenty-five thousand") == 125000


@pytest.mark.req("AUT-3")
def test_execution_blocks():
    paras = [
        "The parties agree.",
        "IN WITNESS WHEREOF the parties have signed this Agreement.",
        "SIGNED by [name] for and on behalf of Example Pte. Ltd.",
        "",
        "By: ____________",
        "Name:",
        "Title:",
        "",
        "Schedule 1 describes the Services in detail.",
        "Executed as a deed by Sample Trading LLP",
        "in the presence of:",
        "Witness signature:",
    ]
    sig = brackets.execution_blocks(paras)
    assert [(s.detail["index"], s.detail["block"]) for s in sig] == [
        (1, 1),
        (2, 1),
        (4, 1),
        (5, 1),
        (6, 1),
        (9, 2),
        (10, 2),
        (11, 2),
    ]
    for s in sig:
        p = paras[s.detail["index"]]
        assert s.text == p[s.span[0] : s.span[1]]
    assert brackets.execution_blocks(["Name: the parties shall agree."]) == []
