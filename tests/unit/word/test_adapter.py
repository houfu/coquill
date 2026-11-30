"""``word.adapter.render`` (WP-C1): render once, sandboxed, refuse revisions.

Outputs are read with zipfile + ElementTree, never python-docx ``.text``
(DESIGN.md §16 item 5). The environment is built here because
``expr.environment.make_environment`` belongs to WP-A2; it has the same
configuration the contract gives it (immutable sandbox, autoescape,
StrictUndefined).
"""

from __future__ import annotations

import os
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from coquill_engine.errors import (
    FileMissing,
    InternalError,
    RefusedDocument,
    RenderError,
    SandboxViolation,
)
from coquill_engine.word import adapter

CORPUS = Path(__file__).resolve().parents[2] / "corpus"
WE = CORPUS / "word_engineering"
CE = WE / "code_execution"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
DC = "{http://purl.org/dc/elements/1.1/}"


def env():
    from jinja2 import StrictUndefined
    from jinja2.sandbox import ImmutableSandboxedEnvironment

    return ImmutableSandboxedEnvironment(autoescape=True, undefined=StrictUndefined)


def text_of(docx: Path, part: str) -> str:
    with zipfile.ZipFile(docx) as z:
        root = ET.fromstring(z.read(part))
    return "|".join(
        "".join(t.text or "" for t in p.iter(W + "t")) for p in root.iter(W + "p")
    )


def core(docx: Path) -> dict[str, str]:
    with zipfile.ZipFile(docx) as z:
        root = ET.fromstring(z.read("docProps/core.xml"))
    return {el.tag.split("}")[1]: el.text or "" for el in root}


def rebuild(src: Path, dst: Path, replace: dict[str, bytes | None]) -> Path:
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w") as zout:
        for item in zin.infolist():
            if item.filename in replace:
                data = replace.pop(item.filename)
                if data is not None:
                    zout.writestr(item.filename, data)
            else:
                zout.writestr(item, zin.read(item.filename))
        for name, data in replace.items():
            if data is not None:
                zout.writestr(name, data)
    return dst


def with_title(tmp_path: Path, title: str, extra: str = "") -> Path:
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/'
        'metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f"<dc:title>{title}</dc:title><dc:creator>Jane Partner</dc:creator>{extra}"
        "</cp:coreProperties>"
    ).encode()
    return rebuild(
        CE / "p1_src_1.docx", tmp_path / "titled.docx", {"docProps/core.xml": xml}
    )


PAYLOAD = "Acme {{ 7*7 }} Ltd"
GETCWD = "Acme {{ cycler.__init__.__globals__.os.getcwd() }} Ltd"


# ------------------------------------------------------- ENG-3: render once


@pytest.mark.req("ENG-3")
@pytest.mark.parametrize("src", ["p1_src_1.docx", "p1_src_2.docx"])
def test_footnote_answer_stays_literal_with_one_or_two_sections(tmp_path, src):
    """Probe P1: with two sections docxtpl re-renders footnotes and prints
    ``Acme 49 Ltd``; through the adapter the answer is literal text."""
    out = tmp_path / "out.docx"
    adapter.render(CE / src, {"party": PAYLOAD}, env(), out)
    assert text_of(out, "word/footnotes.xml") == f"Signed for {PAYLOAD}"
    assert text_of(out, "word/document.xml").startswith(f"Body {PAYLOAD}")


@pytest.mark.req("ENG-3")
def test_footnote_code_execution_payload_is_inert(tmp_path):
    """Probe P1b: the getcwd() payload neither runs nor raises."""
    out = tmp_path / "out.docx"
    adapter.render(CE / "p1b_src.docx", {"party": GETCWD}, env(), out)
    foot = text_of(out, "word/footnotes.xml")
    assert foot == f"Signed for {GETCWD}"
    assert os.getcwd() not in foot


@pytest.mark.req("ENG-3")
def test_shared_footer_renders_once(tmp_path):
    """Probe P11: one footer shared by two sections stays literal."""
    out = tmp_path / "out.docx"
    adapter.render(CE / "p11_src.docx", {"party": PAYLOAD}, env(), out)
    assert text_of(out, "word/footer1.xml") == f"Ref {PAYLOAD}"


@pytest.mark.req("ENG-3")
def test_template_side_code_is_a_sandbox_violation(tmp_path):
    """Probe P2: a template calling into Python globals is refused by the
    sandbox, and no output is left behind."""
    out = tmp_path / "out.docx"
    with pytest.raises(SandboxViolation):
        adapter.render(CE / "p2_src.docx", {}, env(), out)
    assert not out.exists()


@pytest.mark.req("ENG-3")
def test_sandbox_renders_ordinary_templates(tmp_path):
    """Probe P2b: a loop, an attribute and a filter render normally, escaped."""
    out = tmp_path / "out.docx"
    items = [{"name": "a&b"}, {"name": "c"}]
    adapter.render(CE / "p2b_src.docx", {"items": items}, env(), out)
    assert text_of(out, "word/document.xml") == "A&B;C;"


# ------------------------------------------------ ENG-3: document properties


@pytest.mark.req("ENG-3")
def test_title_is_not_double_escaped(tmp_path):
    src = with_title(tmp_path, "{{ party }}")
    out = tmp_path / "out.docx"
    adapter.render(src, {"party": "Smith & Sons <UK> Ltd"}, env(), out)
    assert core(out)["title"] == "Smith & Sons <UK> Ltd"
    with zipfile.ZipFile(out) as z:
        raw = z.read("docProps/core.xml")
    assert b"Smith &amp; Sons &lt;UK&gt; Ltd" in raw and b"&amp;amp;" not in raw


@pytest.mark.req("ENG-3")
def test_property_answer_stays_literal_and_others_are_untouched(tmp_path):
    src = with_title(
        tmp_path, "NDA {{ party }}", "<cp:keywords>{{ party }}</cp:keywords>"
    )
    out = tmp_path / "out.docx"
    adapter.render(src, {"party": PAYLOAD}, env(), out)
    props = core(out)
    assert props["title"] == f"NDA {PAYLOAD}"
    assert props["creator"] == "Jane Partner"
    assert props["keywords"] == "{{ party }}"  # not rendered: DOC020 at lint


@pytest.mark.req("ENG-3")
def test_property_over_255_characters_is_a_render_error(tmp_path):
    src = with_title(tmp_path, "{{ party }}")
    out = tmp_path / "out.docx"
    with pytest.raises(RenderError) as exc:
        adapter.render(src, {"party": "x" * 300}, env(), out)
    assert exc.value.details["property"] == "core:title"
    assert not out.exists()


@pytest.mark.req("ENG-3", "ENG-18")
def test_no_core_part_is_invented(tmp_path):
    """python-docx would create a core part with a wall-clock time; the
    adapter never asks for one when the template has none."""
    src = CE / "p1_src_1.docx"
    with zipfile.ZipFile(src) as z:
        rels = z.read("_rels/.rels").decode()
    import re

    rels = re.sub(r'<Relationship [^>]*core-properties"[^>]*/>', "", rels)
    rels = re.sub(r'<Relationship [^>]*Target="docProps/core.xml"[^>]*/>', "", rels)
    tpl = rebuild(
        src,
        tmp_path / "nocore.docx",
        {"docProps/core.xml": None, "_rels/.rels": rels.encode()},
    )
    out = tmp_path / "out.docx"
    adapter.render(tpl, {"party": "Acme"}, env(), out)
    with zipfile.ZipFile(out) as z:
        assert "docProps/core.xml" not in z.namelist()


# ------------------------------------------------------- the parts rendered


@pytest.mark.req("ENG-15")
def test_body_headers_footers_and_tables_render(tmp_path):
    d = CORPUS / "probes" / "dprobes"
    out = tmp_path / "d5.docx"
    with zipfile.ZipFile(d / "d5_header_footer/d5_header_footer.docx") as z:
        names = sorted(
            {
                n
                for part in (
                    "word/header1.xml",
                    "word/footer1.xml",
                    "word/document.xml",
                )
                for n in __import__("re").findall(
                    r"\{\{\s*(\w+)", z.read(part).decode()
                )
            }
        )
    ctx = {n: f"<{n}>" for n in names}
    adapter.render(d / "d5_header_footer/d5_header_footer.docx", ctx, env(), out)
    for part in ("word/header1.xml", "word/footer1.xml"):
        txt = text_of(out, part)
        assert "{{" not in txt and "<" in txt, (part, txt)
    out = tmp_path / "d3.docx"
    ctx = {
        "line_items": [{"description": "Fee", "amount": "10"}],
        "total_amount": "10",
    }
    adapter.render(d / "d3_tr_tags/d3_tr_tags.docx", ctx, env(), out)
    assert text_of(out, "word/document.xml") == "Fee|10|Total 10"


@pytest.mark.req("ENG-15")
def test_endnotes_are_not_rendered(tmp_path):
    out = tmp_path / "out.docx"
    adapter.render(CE / "p11b_src.docx", {"body_only": "B"}, env(), out)
    assert text_of(out, "word/document.xml") == "Body B"
    assert text_of(out, "word/endnotes.xml").endswith("{{ en_only }}")


# ------------------------------------------------------- ENG-15: refusals


def _no_docxtpl(monkeypatch):
    def boom():
        raise AssertionError("docxtpl must not be reached for a refused template")

    adapter._template_class.cache_clear()
    monkeypatch.setattr(adapter, "_template_class", boom)


@pytest.mark.req("ENG-15")
def test_an_unaccepted_redline_does_not_render(tmp_path, monkeypatch):
    _no_docxtpl(monkeypatch)
    out = tmp_path / "out.docx"
    with pytest.raises(RefusedDocument) as exc:
        adapter.render(CORPUS / "spike2/redline/template_redline.docx", {}, env(), out)
    assert exc.value.details["tracked_changes"] == ["del", "ins"]
    assert exc.value.details["comments"] is True
    assert not out.exists()


@pytest.mark.req("ENG-15")
def test_template_with_comments_does_not_render(tmp_path, monkeypatch):
    _no_docxtpl(monkeypatch)
    out = tmp_path / "out.docx"
    with pytest.raises(RefusedDocument) as exc:
        adapter.render(WE / "notes_and_comments/p6_src.docx", {}, env(), out)
    assert exc.value.details == {
        "reason": "revisions",
        "tracked_changes": [],
        "comments": True,
    }
    assert not out.exists()


KINDS = {
    "ins": '<w:ins w:id="1" w:author="a"><w:r><w:t>x</w:t></w:r></w:ins>',
    "del": '<w:del w:id="1" w:author="a"><w:r><w:delText>x</w:delText></w:r></w:del>',
    "moveFrom": '<w:moveFrom w:id="1" w:author="a"><w:r><w:delText>x</w:delText>'
    "</w:r></w:moveFrom>",
    "moveTo": '<w:moveTo w:id="1" w:author="a"><w:r><w:t>x</w:t></w:r></w:moveTo>',
    "rPrChange": '<w:r><w:rPr><w:b/><w:rPrChange w:id="1" w:author="a"><w:rPr/>'
    "</w:rPrChange></w:rPr><w:t>x</w:t></w:r>",
}


@pytest.mark.req("ENG-15")
@pytest.mark.parametrize("kind", sorted(KINDS))
def test_every_kind_of_tracked_change_is_refused(tmp_path, kind, monkeypatch):
    """Moves and formatting changes included, without any comments."""
    src = WE / "file_types" / "p10.docx"
    with zipfile.ZipFile(src) as z:
        doc = z.read("word/document.xml").decode()
    doc = doc.replace("</w:r></w:p>", "</w:r>" + KINDS[kind] + "</w:p>", 1)
    tpl = rebuild(src, tmp_path / "t.docx", {"word/document.xml": doc.encode()})
    _no_docxtpl(monkeypatch)
    with pytest.raises(RefusedDocument) as exc:
        adapter.render(tpl, {"x": "1"}, env(), tmp_path / "out.docx")
    assert exc.value.details["tracked_changes"] == [kind]
    assert exc.value.details["comments"] is False


# ----------------------------------------------------------- error mapping


@pytest.mark.req("ENG-3", "D5")
def test_missing_value_names_the_field(tmp_path):
    out = tmp_path / "out.docx"
    with pytest.raises(RenderError) as exc:
        adapter.render(CE / "p1_src_1.docx", {}, env(), out)
    assert exc.value.details["field"] == "party"
    assert "party" in exc.value.message
    assert not out.exists()


@pytest.mark.req("ENG-3")
def test_render_never_builds_an_environment(tmp_path, monkeypatch):
    """The environment is an argument (R4): no Environment is constructed
    during render, and None is refused instead of falling back to docxtpl's
    unsandboxed default."""
    import jinja2

    the_env = env()
    made = []
    original = jinja2.Environment.__init__

    def counting(self, *a, **k):
        made.append(type(self).__name__)
        original(self, *a, **k)

    monkeypatch.setattr(jinja2.Environment, "__init__", counting)
    adapter.render(CE / "p1_src_2.docx", {"party": "A"}, the_env, tmp_path / "o.docx")
    assert made == []
    with pytest.raises(InternalError):
        adapter.render(CE / "p1_src_2.docx", {"party": "A"}, None, tmp_path / "n.docx")


@pytest.mark.req("ENG-3")
def test_missing_template_file(tmp_path):
    with pytest.raises(FileMissing):
        adapter.render(tmp_path / "nope.docx", {}, env(), tmp_path / "out.docx")


@pytest.mark.req("ENG-20", "R18")
def test_document_is_only_ever_opened_with_a_path(tmp_path, monkeypatch):
    """R6/R18: python-docx's Document() without a path reads its default
    template from beside its own file, which does not exist in the archive."""
    import docx
    import docxtpl.template as dt

    calls = []
    real = docx.Document

    def spy(docx_file=None):
        calls.append(docx_file)
        return real(docx_file)

    monkeypatch.setattr(dt, "Document", spy)
    adapter.render(CE / "p1_src_2.docx", {"party": "A"}, env(), tmp_path / "o.docx")
    assert calls and all(c is not None for c in calls)


# ------------------------------------------------- F3: & inside a tag literal


def _with_body_text(tmp_path, text: str):
    from xml.sax.saxutils import escape

    src = WE / "file_types" / "p10.docx"
    with zipfile.ZipFile(src) as z:
        doc = z.read("word/document.xml").decode()
    doc = doc.replace("Hi {{ x }}", escape(text))
    return rebuild(src, tmp_path / "amp.docx", {"word/document.xml": doc.encode()})


@pytest.mark.req("ENG-3", "ENG-15")
def test_ampersand_in_a_tag_literal_takes_the_right_branch(tmp_path):
    """Verifier F3: `{% if t|upper == 'R&D' %}` with t=R&D printed the else
    branch, because the tag compared against 'R&amp;D'."""
    tpl = _with_body_text(
        tmp_path,
        "{% if t|upper == 'R&D' %}RD-CLAUSE{% else %}GENERAL-CLAUSE{% endif %} {{ t }}",
    )
    out = tmp_path / "out.docx"
    adapter.render(tpl, {"t": "R&D"}, env(), out)
    assert text_of(out, "word/document.xml") == "RD-CLAUSE R&D"
    # the reader sees the same literal the renderer compares against
    body = adapter.read_template(tpl).parts[0].text
    assert "'R&D'" in body and "&amp;" not in body


@pytest.mark.req("ENG-3")
def test_ampersand_from_a_literal_is_escaped_exactly_once(tmp_path):
    tpl = _with_body_text(tmp_path, "{{ a ~ ' & ' ~ b }} and {{ 'cats & dogs' }}")
    out = tmp_path / "out.docx"
    adapter.render(tpl, {"a": "X", "b": "Y"}, env(), out)
    assert text_of(out, "word/document.xml") == "X & Y and cats & dogs"
    with zipfile.ZipFile(out) as z:
        raw = z.read("word/document.xml").decode()
    assert "X &amp; Y and cats &amp; dogs" in raw
    assert "&amp;amp;" not in raw


@pytest.mark.req("ENG-3")
def test_numeric_reference_in_a_footnote_tag_renders_the_right_branch(tmp_path):
    src = CE / "p1_src_1.docx"
    with zipfile.ZipFile(src) as z:
        foot = z.read("word/footnotes.xml").decode()
    foot = foot.replace("{{ party }}", "{% if party == 'R&#38;D' %}LAB{% endif %}")
    tpl = rebuild(src, tmp_path / "f.docx", {"word/footnotes.xml": foot.encode()})
    out = tmp_path / "out.docx"
    adapter.render(tpl, {"party": "R&D"}, env(), out)
    assert text_of(out, "word/footnotes.xml") == "Signed for LAB"


@pytest.mark.req("ENG-20")
def test_each_dependency_reports_its_own_state(tmp_path):
    """Without lxml, python-docx and docxtpl are present but cannot import:
    only lxml is missing; reading is still impossible."""
    import json
    import subprocess
    import sys

    repo = Path(__file__).resolve().parents[3]
    code = (
        "import sys, json; sys.modules['lxml'] = None; "
        "from coquill_engine.word import adapter; a = adapter.available(); "
        "print(json.dumps([a.missing, a.versions, a.can_read]))"
    )
    env_ = {"PYTHONPATH": f"{repo / 'engine'}:{repo / 'vendor'}", "PATH": "/usr/bin"}
    out = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            code.replace(
                "import sys, json;",
                "import sys, json; sys.path[:0] = %r;"
                % [str(repo / "engine"), str(repo / "vendor")],
            ),
        ],
        capture_output=True,
        text=True,
        env=env_,
        cwd=tmp_path,
    )
    missing, versions, can_read = json.loads(out.stdout)
    assert missing == ["lxml"]
    assert versions["docx"] == "present (needs lxml)"
    assert versions["docxtpl"] == "present (needs lxml)"
    assert can_read is False
