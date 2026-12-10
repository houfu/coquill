"""Generate the Word fixtures for issue #16 (and for the analyzer-lint test of PR #19).

v4 reads Word only, so the Markdown repro in the issue and the Markdown fixture of
PR #19 are turned into .docx files: one paragraph per source line, plain runs, with
Word's smart quotes kept as typed.  Run from anywhere:

    python3 tests/corpus/generators/make_issue16.py

Needs python-docx (``uv run --with python-docx --with lxml python ...`` also works).
The core properties are fixed, but python-docx stamps zip entries with the current time,
so the file hash changes on every run.  Tests must read the content, not the hash; the
sha256 in MANIFEST.md is that of the committed copy.
"""

import datetime
import pathlib

from docx import Document

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE.parent / "issue16"
FIXED = datetime.datetime(2026, 1, 1, 0, 0, 0)

# The repro from issue #16, exactly as filed (the quotes around siac are U+201C/U+201D).
ISSUE16_LINES = [
    "{%p if jurisdiction_type == “siac” %}",
    "... SIAC clause ...",
    "{%p endif %}",
    "{%p for party in parties_list %}",
    "{{ party.name }}, incorporated in {{ party.place_of_incorporation }}",
    "{%p endfor %}",
    "This Agreement is governed by {{ country_name(governing_law) }}.",
]

# PR #19's fixture tests/fixtures/templates/word_artifacts/template.md, one paragraph per line
# (blank lines of the source are dropped; Word would carry them as empty paragraphs).
PR19_LINES = [
    "{%p if jurisdiction_type == “siac” %}",
    "This Agreement shall be governed by the SIAC Rules.",
    "{%p endif %}",
    "Parties:",
    "{%p for party in parties_list %}",
    "- {{ party.name }}, incorporated in {{ party.place_of_incorporation }}",
    "{%p endfor %}",
    "This Agreement is governed by {{ country_name(governing_law) }}.",
]


def build(lines, name, title):
    doc = Document()
    for line in lines:
        doc.add_paragraph(line)
    cp = doc.core_properties
    cp.author = "CoQuill test corpus"
    cp.last_modified_by = "CoQuill test corpus"
    cp.title = title
    cp.created = FIXED
    cp.modified = FIXED
    cp.revision = 1
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / name
    doc.save(path)
    return path


if __name__ == "__main__":
    print(build(ISSUE16_LINES, "issue16_repro.docx", "Issue 16 repro"))
    print(build(PR19_LINES, "pr19_word_artifacts.docx", "PR 19 word_artifacts fixture"))
