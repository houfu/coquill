"""Text to Word and back (DESIGN.md §27): ``word.fromtext`` builds a .docx
from Markdown or plain text, ``word.tomarkdown`` renders a .docx as Markdown.
"""

from __future__ import annotations

import zipfile

import pytest

from coquill_engine.word import fromtext, tomarkdown
from coquill_engine.word.text import docx_to_text

LETTER = """\
{{ sender_name }}
{{ sender_address }}

{{ letter_date }}

Dear {{ recipient_name }},

## Notice about order {{ order_ref }}

We write about **your order** and *nothing else*.

| Item | Amount |
| --- | ---: |
| Order {{ order_ref }} | {{ gross }} |
| Balance | {{ net }} |

{% if include_warning %}
1. Please pay within {{ days }} days.
2. We may otherwise act.
{% endif %}

Yours faithfully,
{{ sender_name }}
"""


def document_xml(data: bytes) -> str:
    import io

    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return z.read("word/document.xml").decode("utf-8")


@pytest.mark.req("GEN-18")
def test_same_text_gives_the_same_bytes():
    assert fromtext.docx_bytes(LETTER) == fromtext.docx_bytes(LETTER)
    assert fromtext.docx_bytes(LETTER) != fromtext.docx_bytes(LETTER + "\nMore.\n")


@pytest.mark.req("GEN-18")
def test_blocks_are_read_as_written():
    kinds = [(b.kind, b.level) for b in fromtext.parse(LETTER)]
    assert kinds == [
        ("para", 0),
        ("para", 0),
        ("para", 0),
        ("heading", 2),
        ("para", 0),
        ("table", 0),
        ("control", 0),
        ("list", 0),
        ("list", 0),
        ("control", 0),
        ("para", 0),
    ]
    table = next(b for b in fromtext.parse(LETTER) if b.kind == "table")
    assert table.aligns == ["", "right"]
    assert len(table.rows) == 3


@pytest.mark.req("GEN-18")
def test_block_tag_alone_on_a_line_becomes_a_paragraph_tag():
    blocks = fromtext.parse("{% if a %}\nText {{ b }}\n{% endif %}\n")
    assert [b.kind for b in blocks] == ["control", "para", "control"]
    assert blocks[0].spans[0].text == "{%p if a %}"
    assert blocks[2].spans[0].text == "{%p endif %}"
    # a tag inside a sentence is left alone
    inline = fromtext.parse("Pay {% if a %}now{% endif %}.\n")
    assert inline[0].spans[0].text == "Pay {% if a %}now{% endif %}."


@pytest.mark.req("GEN-18")
def test_table_row_holding_one_block_tag_becomes_a_row_tag():
    text = (
        "| Item | Fee |\n| --- | --- |\n| {% for m in items %} | |\n"
        "| {{ m.title }} | {{ m.fee }} |\n| {% endfor %} | |\n"
    )
    table = fromtext.parse(text)[0]
    assert table.rows[1][0][0].text == "{%tr for m in items %}"
    assert table.rows[3][0][0].text == "{%tr endfor %}"


@pytest.mark.req("GEN-18")
def test_a_tag_is_never_split_or_read_as_markdown():
    spans = fromtext.inline("**{{ a_b * c }}** and {{ x|date('d *MMMM*') }}")
    assert [(s.text, s.bold) for s in spans] == [
        ("{{ a_b * c }}", True),
        (" and {{ x|date('d *MMMM*') }}", False),
    ]
    xml = document_xml(fromtext.docx_bytes("**{{ a_b * c }}**\n"))
    assert "{{ a_b * c }}" in xml


@pytest.mark.req("GEN-18")
def test_underscore_and_unclosed_asterisk_are_literal():
    spans = fromtext.inline("snake_case_name and ____ and 2 * 3 and *open")
    assert len(spans) == 1 and not spans[0].italic
    assert spans[0].text == "snake_case_name and ____ and 2 * 3 and *open"
    assert fromtext.inline(r"\*not italic\*")[0].text == "*not italic*"


@pytest.mark.req("GEN-18")
def test_list_markers_stay_in_the_text():
    blocks = fromtext.parse("1. One\n   (a) Sub\n- Dash\n")
    assert [b.kind for b in blocks] == ["list", "list", "list"]
    assert [b.spans[0].text for b in blocks] == ["1. One", "(a) Sub", "- Dash"]
    assert blocks[1].level == 3


@pytest.mark.req("GEN-18")
def test_lines_of_one_block_are_line_breaks_not_paragraphs(tmp_path):
    out = tmp_path / "a.docx"
    fromtext.write_docx("Alder Works\n1 Fern Road\n\nNext.\n", out)
    assert docx_to_text(out) == "Alder Works\n1 Fern Road\nNext.\n"
    assert document_xml(out.read_bytes()).count("<w:p>") == 2


@pytest.mark.req("GEN-18")
def test_markdown_survives_the_round_trip(tmp_path):
    text = (
        "Alder Works\n1 Fern Road\n\n# Title\n\n## Part *one*\n\n"
        "We write about **your order**, 2 \\* 3.\n\n"
        "| Item | Amount | Note |\n| --- | ---: | :---: |\n| A \\| B | S$100 | ok |\n\n"
        "1. First\n2. Second\n   (a) Inner\n\n---\n\nYours,\nAlder\n"
    )
    out = tmp_path / "a.docx"
    fromtext.write_docx(text, out)
    assert tomarkdown.docx_to_markdown(out) == text


@pytest.mark.req("GEN-18")
def test_xml_special_characters_are_escaped(tmp_path):
    out = tmp_path / "a.docx"
    fromtext.write_docx('Baker & Finch <LLP> "quoted"\n', out)
    assert docx_to_text(out) == 'Baker & Finch <LLP> "quoted"\n'


@pytest.mark.req("GEN-18")
def test_empty_text_is_still_a_document(tmp_path):
    out = tmp_path / "a.docx"
    fromtext.write_docx("", out)
    assert docx_to_text(out) == "\n"
    assert not fromtext.has_tags("plain") and fromtext.has_tags("a {{ b }}")
