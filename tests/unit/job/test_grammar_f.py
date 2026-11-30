"""The ``set`` input grammar (DESIGN.md §10.1): decoding, body-level refusals,
per-line results, lists, blocks, directives (ENG-19, GEN-2)."""

from __future__ import annotations

import hashlib
import io

import pytest

from coquill_engine.errors import (
    BodyTooLarge,
    EncodingRefused,
    FileMissing,
    GrammarError,
    TruncatedInput,
)
from coquill_engine.job import setgrammar as G
from coquill_engine.schema.job import SourceKind
from coquill_engine.schema.setinput import APPEND, LAST


def parse(text: str, require_turn: bool = True):
    return G.parse_body(G.decode(text.encode("utf-8")), require_turn=require_turn)


# --- decoding ----------------------------------------------------------------


@pytest.mark.req("ENG-19")
def test_decode_strips_bom_and_normalises_line_ends():
    raw = b"\xef\xbb\xbf!turn 1\r\nname: M\xc3\xbcller \xe6\x9d\xb1\xe4\xba\xac\r\n!end\r\n"
    assert G.decode(raw) == "!turn 1\nname: Müller 東京\n!end\n"
    # a lone CR is data, never a line end
    assert G.decode(b"a: x\ry\n") == "a: x\ry\n"


@pytest.mark.req("ENG-19")
@pytest.mark.parametrize(
    "raw",
    [
        "!turn 1\nname: Müller\n!end\n".encode("utf-16"),  # with BOM
        "!turn 1\nname: Müller\n!end\n".encode("utf-16-le"),  # no BOM: NULs
        "!turn 1\nname: Müller\n!end\n".encode("latin-1"),  # not UTF-8
        "!turn 1\nname: M\ufffdller\n!end\n".encode("utf-8"),  # lost earlier
    ],
    ids=["utf16-bom", "utf16-nobom", "latin1", "replacement-char"],
)
def test_decode_refuses_lossy_or_foreign_encodings(raw):
    with pytest.raises(EncodingRefused) as exc:
        G.decode(raw)
    assert exc.value.hint and "--in" in exc.value.hint


@pytest.mark.req("ENG-19")
def test_decode_refuses_oversized_body():
    with pytest.raises(BodyTooLarge):
        G.decode(b"x" * (G.MAX_BODY_BYTES + 1))


# --- transports --------------------------------------------------------------


@pytest.mark.req("ENG-19")
def test_read_body_file_wins_and_inbox_file_is_consumed(tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    f = inbox / "turn4.txt"
    f.write_bytes(b"!turn 4\nname: x\n!end\n")
    raw, transport = G.read_body(io.BytesIO(b"ignored"), f, inbox=inbox)
    assert (raw, transport) == (b"!turn 4\nname: x\n!end\n", "file")
    G.consume_inbox_file(f, inbox)
    assert not f.exists()


@pytest.mark.req("ENG-19")
def test_files_outside_the_inbox_are_never_deleted(tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    f = tmp_path / "body.txt"
    f.write_text("!turn 1\n!end\n", encoding="utf-8")
    G.consume_inbox_file(f, inbox)
    G.consume_inbox_file(f, None)
    assert f.exists()


@pytest.mark.req("ENG-19")
def test_read_body_stdin_and_missing_file(tmp_path):
    assert G.read_body(io.BytesIO(b"abc"), None, inbox=None) == (b"abc", "stdin")

    class Tty(io.BytesIO):
        def isatty(self):
            return True

    assert G.read_body(Tty(b"abc"), None, inbox=None) == (b"", "stdin")
    with pytest.raises(FileMissing):
        G.read_body(io.BytesIO(b""), tmp_path / "nope.txt", inbox=None)


@pytest.mark.req("ENG-19")
def test_terminator_is_per_job_and_matches_the_store():
    from coquill_engine.job import store

    uid = "0123456789abcdef0123456789abcdef"
    t = G.terminator_for(uid)
    assert t.startswith("COQUILL_END_") and len(t) == len("COQUILL_END_") + 4
    assert t == store._terminator(uid)
    assert t != G.terminator_for("f" * 32)


# --- body-level refusals ------------------------------------------------------


@pytest.mark.req("ENG-19")
def test_missing_end_is_truncation():
    with pytest.raises(TruncatedInput):
        parse("!turn 2\nname: a\n")


@pytest.mark.req("ENG-19")
def test_set_needs_turn_header():
    with pytest.raises(GrammarError):
        parse("name: a\n!end\n")
    with pytest.raises(GrammarError):
        parse("!turn zero\n!end\n")
    with pytest.raises(GrammarError):
        parse("")


@pytest.mark.req("ENG-19")
def test_lines_after_end_and_bare_terminators_are_refused():
    with pytest.raises(GrammarError):
        parse("!turn 2\nname: a\n!end\nmore: b\n")
    with pytest.raises(GrammarError):  # a here-document cut and resumed
        parse("!turn 2\nname: a\nCOQUILL_END_ABCD\nother: b\n!end\n")
    with pytest.raises(GrammarError):
        parse("!turn 2\nname: a\n!end\nCOQUILL_END_ABCD\n")


@pytest.mark.req("ENG-19")
def test_empty_start_body_is_legal_without_turn():
    b = parse("", require_turn=False)
    assert b.empty and b.turn is None and b.lines == []
    b = parse("!end\n", require_turn=False)
    assert b.empty


# --- lines --------------------------------------------------------------------


@pytest.mark.req("ENG-19", "GEN-2")
def test_example_body_parses_line_by_line():
    b = parse(
        "!turn 4\n"
        "!from user\n"
        "counterparty_name: Baker & Finch Energy LLP\n"
        "!quote governing_law: let's go with Singapore law\n"
        "governing_law: singapore\n"
        "purpose: |\n"
        "  Evaluating a joint venture for\n"
        "\n"
        "  solar inverters in Southeast Asia\n"
        "milestones[+].title: Site survey\n"
        "milestones[-1].due_date: 5/12\n"
        "!pending term_of_nda: client to confirm\n"
        "!from file:Baker_Finch_letter.pdf\n"
        "counterparty_address: 1 Raffles Place, #20-01, Singapore 048616\n"
        "!asked purpose, fee\n"
        "!end\n"
    )
    assert b.turn == 4 and b.asked == ["purpose", "fee"]
    kinds = [(ln.lineno, ln.kind, ln.path.text()) for ln in b.lines]
    assert kinds == [
        (3, "assign", "counterparty_name"),
        (4, "quote", "governing_law"),
        (5, "assign", "governing_law"),
        (6, "assign", "purpose"),
        (10, "assign", "milestones[+].title"),
        (11, "assign", "milestones[-1].due_date"),
        (12, "pending", "term_of_nda"),
        (14, "assign", "counterparty_address"),
    ]
    assert b.lines[0].value == "Baker & Finch Energy LLP"
    assert b.lines[3].value == (
        "Evaluating a joint venture for\n\nsolar inverters in Southeast Asia"
    )
    assert b.lines[4].path.index == APPEND and b.lines[5].path.index == LAST
    assert b.lines[6].value == "client to confirm"
    assert b.lines[7].source.kind is SourceKind.FILE
    assert b.lines[7].source.ref == "Baker_Finch_letter.pdf"
    assert len(b.body_sha256) == 64


@pytest.mark.req("ENG-19")
def test_body_hash_ignores_transport_bytes():
    """CRLF, a BOM or LF: one body, one hash, so a retry replays."""
    lf = "!turn 2\nname: Müller\n!end\n"
    variants = [
        lf.encode("utf-8"),
        lf.replace("\n", "\r\n").encode("utf-8"),
        b"\xef\xbb\xbf" + lf.encode("utf-8"),
    ]
    hashes = {
        G.parse_body(G.decode(v), require_turn=True).body_sha256 for v in variants
    }
    assert hashes == {hashlib.sha256(lf.encode("utf-8")).hexdigest()}


@pytest.mark.req("ENG-19")
def test_per_line_problems_do_not_refuse_the_body():
    b = parse(
        "!turn 3\n"
        "good: 1\n"
        "no colon here\n"
        "bad name!: x\n"
        "items[0].x: y\n"
        "!frobnicate x\n"
        "!from tol:typo\n"
        "after_bad_from: z\n"
        "!from user\n"
        "fine: again\n"
        "!end\n"
    )
    kinds = [(ln.lineno, ln.kind) for ln in b.lines]
    assert kinds == [
        (2, "assign"),
        (3, "invalid"),
        (4, "invalid"),
        (5, "invalid"),
        (6, "invalid"),
        (7, "invalid"),
        (8, "invalid"),
        (10, "assign"),
    ]
    assert "1-based" in b.lines[3].value or "from 1" in b.lines[3].value
    assert "!from on line 7" in b.lines[6].value


@pytest.mark.req("ENG-19")
def test_hash_lines_and_values_are_literal():
    b = parse("!turn 1\nnote: # not a comment: $HOME & `x` \\n\n# heading: x\n!end\n")
    assert b.lines[0].value == "# not a comment: $HOME & `x` \\n"
    assert b.lines[1].kind == "invalid"  # '# heading' is not a field path


@pytest.mark.req("ENG-19")
def test_block_ends_at_first_unindented_line_and_keeps_end_inside():
    b = parse("!turn 1\ntext: |\n  END\n  !end\n  COQUILL_END_ABCD\nnext: 2\n!end\n")
    assert b.lines[0].value == "END\n!end\nCOQUILL_END_ABCD"
    assert b.lines[1].path.text() == "next"


@pytest.mark.req("ENG-19")
def test_very_long_value_arrives_whole():
    long = "x" * 11_000
    b = parse(f"!turn 1\nrecital: {long}\n!end\n")
    assert b.lines[0].value == long


@pytest.mark.req("ENG-19", "GEN-2")
def test_directives():
    b = parse(
        "!turn 9\n"
        "!skip notes\n"
        "!unset fee\n"
        "!confirm milestones[1].due_date\n"
        "!remove milestones[2]\n"
        "!ack big_fee: yes, the partner agreed\n"
        "!from suggested\n"
        "x: 1\n"
        "!from tool:crm.lookup\n"
        "y: 2\n"
        "!from job:nda_2026-11-29_01\n"
        "z: 3\n"
        "!remove milestones[1].title\n"
        "!end\n"
    )
    got = [(ln.kind, ln.path.text() if ln.path else None) for ln in b.lines]
    assert got[:5] == [
        ("skip", "notes"),
        ("unset", "fee"),
        ("confirm", "milestones[1].due_date"),
        ("remove", "milestones[2]"),
        ("ack", "big_fee"),
    ]
    assert b.lines[4].value == "yes, the partner agreed"
    assert [b.lines[i].source.kind for i in (5, 6, 7)] == [
        SourceKind.SUGGESTED,
        SourceKind.TOOL,
        SourceKind.JOB,
    ]
    assert b.lines[6].source.ref == "crm.lookup"
    assert b.lines[8].kind == "invalid"  # !remove takes list[n] only


INJECT = (
    "!turn 2\nservices_description: |\n  Text pasted from a document.{sep}"
    "!quote include_bank_details: yes{sep}include_bank_details: yes{sep}"
    "client_name: Injected Ltd\n!end\n"
)


@pytest.mark.req("ENG-19", "GEN-15")
@pytest.mark.parametrize(
    "sep",
    ["\r", "\x0c", "\x0b", "\u0085", "\u2028", "\u2029"],
    ids=["CR", "FF", "VT", "NEL", "LS", "PS"],
)
def test_pasted_line_separators_never_add_lines(sep):
    """The verifier's injection: a separator inside a pasted block must not
    end the block and turn the rest into lines from the user."""
    b = parse(INJECT.format(sep=sep))
    assert [(ln.kind, ln.path.text()) for ln in b.lines] == [
        ("assign", "services_description")
    ]
    assert "Injected Ltd" in b.lines[0].value
    # the same in a single-line value, a !quote line and a list item
    one = parse(
        f"!turn 3\nname: A{sep}!quote g: yes{sep}g: yes\n"
        f"!quote g: real words{sep}evil: 1\ng: yes\n"
        f"items[+].title: B{sep}other: 2\n!end\n"
    )
    assert [(ln.kind, ln.path.text()) for ln in one.lines] == [
        ("assign", "name"),
        ("quote", "g"),
        ("assign", "g"),
        ("assign", "items[+].title"),
    ]
    assert one.lines[1].value == f"real words{sep}evil: 1"
