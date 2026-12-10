"""Control characters by field type (ENG-3; report 13 item 2)."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

import pytest

from coquill_engine.errors import EncodingRefused
from coquill_engine.schema.common import FieldType as T
from coquill_engine.values.normalise import normalise

REPO = Path(__file__).resolve().parents[3]
CORPUS = REPO / "tests" / "corpus" / "word_engineering"

SINGLE_LINE = [T.TEXT, T.EMAIL, T.CHOICE, T.NUMBER, T.MONEY, T.DATE]


def _controls(text: str) -> list[str]:
    return [c for c in text if unicodedata.category(c) == "Cc" and c not in "\n\t"]


@pytest.mark.req("ENG-3", "ENG-6")
@pytest.mark.parametrize("ftype", SINGLE_LINE)
@pytest.mark.parametrize(
    "raw,expected",
    [
        ("Acme\x07Ltd", "AcmeLtd"),  # BEL split a numbered paragraph
        ("Acme\x0cLtd", "AcmeLtd"),  # FF: page break plus an extra paragraph
        ("Acme\x0bLtd", "Acme Ltd"),  # VT from Word's manual line break
        ("Acme\tLtd", "Acme Ltd"),  # TAB became a tab element
        ("Acme\nLtd", "Acme Ltd"),  # LF became a line break
        ("Acme\rLtd", "Acme Ltd"),
        ("Acme\r\nLtd", "Acme Ltd"),  # CRLF is one break
        ("Acme\x1bLtd", "AcmeLtd"),
        ("Acme\x7fLtd", "AcmeLtd"),
        ("Acme\x9bLtd", "AcmeLtd"),  # C1
    ],
)
def test_report13_table_single_line(ftype, raw, expected):
    result = normalise(raw, ftype)
    assert result.text == expected
    assert not _controls(result.text)


@pytest.mark.req("ENG-3", "ENG-6")
@pytest.mark.parametrize(
    "raw,expected",
    [
        ("Acme\x07Ltd", "AcmeLtd"),
        ("Acme\x0cLtd", "AcmeLtd"),
        ("Acme\x0bLtd", "Acme\nLtd"),
        ("Acme\tLtd", "Acme\tLtd"),
        ("Acme\nLtd", "Acme\nLtd"),
        ("Acme\r\nLtd", "Acme\nLtd"),
        ("Acme\rLtd", "Acme\nLtd"),
        ("a\x0b\x0bb", "a\n\nb"),
        ("Acme\x1bLtd", "AcmeLtd"),
    ],
)
def test_report13_table_text_block(raw, expected):
    assert normalise(raw, T.TEXT_BLOCK).text == expected


@pytest.mark.req("ENG-3", "ENG-6")
def test_text_block_trims_lines_and_outer_blank_lines():
    raw = "\n\n  first line   \r\nsecond\t\n\n\nthird  \n\n"
    assert normalise(raw, T.TEXT_BLOCK).text == "  first line\nsecond\n\n\nthird"


@pytest.mark.req("ENG-3", "ENG-6")
def test_single_line_trims_edges_but_keeps_inner_spaces():
    assert normalise("  a  b \n", T.TEXT).text == "a  b"


@pytest.mark.req("ENG-3", "ENG-6")
@pytest.mark.parametrize("ftype", list(T))
@pytest.mark.parametrize("bad", ["a\x00b", "M�ller", "x\ud800y"])
def test_nul_replacement_char_and_surrogates_are_refused(ftype, bad):
    with pytest.raises(EncodingRefused):
        normalise(bad, ftype)


@pytest.mark.req("ENG-3", "GEN-13")
@pytest.mark.parametrize("ftype", [T.TEXT, T.TEXT_BLOCK, T.DATE])
def test_bom_and_review_sentinels_are_stripped(ftype):
    result = normalise("﻿xy﻿", ftype)
    assert result.text == "xy"
    assert result.changed
    assert set(result.removed) == {repr("﻿"), repr(""), repr("")}


@pytest.mark.req("ENG-3")
def test_nfc_composes_combining_marks():
    decomposed = "Müller"
    result = normalise(decomposed, T.TEXT)
    assert result.text == "Müller"
    assert result.changed
    assert not result.encoding_suspect


@pytest.mark.req("ENG-3")
def test_removed_lists_each_character_once_in_order():
    result = normalise("a\x07b\x0cc\x07", T.TEXT)
    assert result.removed == [repr("\x07"), repr("\x0c")]
    assert result.changed


@pytest.mark.req("ENG-3")
def test_unchanged_text_reports_unchanged():
    result = normalise("Acme Ltd", T.TEXT)
    assert (result.text, result.changed, result.removed) == ("Acme Ltd", False, [])


@pytest.mark.req("ENG-3", "ENG-6")
@pytest.mark.parametrize(
    "raw,suspect",
    [
        ("M?ller", True),
        ("Z?rich Insurance", True),
        ("Really?", False),  # question mark at a word end
        ("What? No", False),
        ("Müller?x", False),  # real non-ASCII present: not a loss
        ("a?b Müller", False),
    ],
)
def test_encoding_suspect_is_a_question_mark_between_letters(raw, suspect):
    assert normalise(raw, T.TEXT).encoding_suspect is suspect


@pytest.mark.req("ENG-3")
@pytest.mark.parametrize("ftype", [T.MONEY, T.NUMBER, T.DATE, T.EMAIL, T.CHOICE])
def test_encoding_suspect_only_applies_to_text_types(ftype):
    assert normalise("M?ller", ftype).encoding_suspect is False


@pytest.mark.req("ENG-3")
@pytest.mark.parametrize(
    "ftype,expected",
    [(T.TEXT, "a b"), (T.TEXT_BLOCK, "a\nb")],
)
def test_unicode_line_separators(ftype, expected):
    for sep in ("\x85", " ", " "):
        assert normalise(f"a{sep}b", ftype).text == expected


@pytest.mark.req("ENG-3")
def test_noncharacters_illegal_in_xml_are_removed():
    assert normalise("a￾b￿c", T.TEXT).text == "abc"


@pytest.mark.req("ENG-3", "ENG-6")
def test_every_ascii_control_is_handled_in_every_type():
    """No C0 or C1 control (other than tab and newline in a block) survives."""
    allc0c1 = "".join(chr(i) for i in list(range(0, 0x20)) + list(range(0x7F, 0xA0)))
    for ftype in T:
        raw = "".join(c for c in allc0c1 if c != "\x00")
        out = normalise("x" + raw + "y", ftype).text
        allowed = "\n\t" if ftype is T.TEXT_BLOCK else ""
        assert all(c in allowed for c in out if unicodedata.category(c) == "Cc")


@pytest.mark.req("ENG-3", "ENG-6")
def test_corpus_logs_name_the_characters_the_table_tests(tmp_path):
    """The report 13 table is the recorded probe log: every hostile character
    in the logs is one this module neutralises."""
    log = (CORPUS / "logs" / "probe3b_log.txt").read_text(encoding="utf-8")
    seen = set(re.findall(r"'Acme(.*?)Ltd'", log))
    assert {"\\x07", "\\x0c", "\\n", "\\x0b"} <= seen
    for escaped in seen:
        raw = escaped.encode().decode("unicode_escape")
        out = normalise(f"Acme{raw}Ltd", T.TEXT).text
        assert out in ("AcmeLtd", "Acme Ltd")


def _body_paragraphs(docx: Path) -> tuple[int, int]:
    import zipfile

    xml = zipfile.ZipFile(docx).read("word/document.xml").decode()
    body = xml[xml.index("<w:body") :]
    return len(re.findall(r"<w:p[ >]", body)), len(re.findall(r"<w:numPr>", body))


def _render(src: Path, out: Path, value: str) -> Path:
    from docxtpl import DocxTemplate

    tpl = DocxTemplate(str(src))
    tpl.render({"a": value})
    tpl.save(str(out))
    return out


@pytest.mark.req("ENG-3", "ENG-6")
@pytest.mark.parametrize("char", ["\x07", "\x0c", "\t", "\n", "\x0b"])
def test_corpus_numbered_paragraph_stays_one_paragraph(tmp_path, char):
    """p3c_src.docx has one numbered paragraph ``The Client is {{ a }}.``.
    Raw BEL and FF split it (the defect); normalised values never do."""
    pytest.importorskip("docxtpl")
    src = CORPUS / "control_characters" / "p3c_src.docx"
    raw_paras, _ = _body_paragraphs(
        _render(src, tmp_path / "raw.docx", f"Acme{char}Ltd")
    )
    clean = normalise(f"Acme{char}Ltd", T.TEXT).text
    paras, numbered = _body_paragraphs(_render(src, tmp_path / "clean.docx", clean))
    assert (paras, numbered) == (1, 1)
    if char in "\x07\x0c":
        assert raw_paras > 1  # the control: without normalisation it is a defect


@pytest.mark.req("ENG-3", "ENG-6")
def test_corpus_vertical_tab_crashes_footer_unless_normalised(tmp_path):
    """p3_src.docx has ``{{ a }}`` in the body and in a footer. A raw VT crashes
    the render (XMLSyntaxError) in the footer; the normalised value renders."""
    pytest.importorskip("docxtpl")
    src = CORPUS / "control_characters" / "p3_src.docx"
    raw = "Line1\x0bLine2"
    crashed = False
    try:
        _render(src, tmp_path / "raw.docx", raw)
    except Exception:
        crashed = True
    assert crashed
    clean = normalise(raw, T.TEXT).text
    assert clean == "Line1 Line2"
    out = _render(src, tmp_path / "clean.docx", clean)
    import zipfile

    footer = zipfile.ZipFile(out).read("word/footer1.xml").decode()
    assert "Line1 Line2" in footer
