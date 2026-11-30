"""ENG-20 conformance suite: every docxtpl / python-docx behaviour the engine
relies on, asserted against the vendored copies. An upgrade is a test run:
bump vendor/VERSIONS.toml, re-vendor, run this file.

Two kinds of test:
* **Relied on**: what ``word/adapter.py`` uses (patch_xml, render's part
  sequence and hooks, render_xml_part, Part._blob, core-property access...).
* **Pinned quirks**: upstream behaviours the adapter overrides or works
  around (footnotes rendered once per section, double-escaped properties,
  six properties only, endnotes/comments unrendered, the variable finder
  missing footnotes). If an upgrade changes one of these, its test fails
  loudly so the override can be re-examined, not silently kept.
"""

from __future__ import annotations

import re
import tomllib
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from coquill_engine.schema.common import Story
from coquill_engine.schema.reader import RENDERED_PROPERTIES
from coquill_engine.word import adapter

REPO = Path(__file__).resolve().parents[3]
CORPUS = REPO / "tests" / "corpus"
WE = CORPUS / "word_engineering"
CE = WE / "code_execution"
DP = CORPUS / "probes" / "dprobes"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
PROBES = sorted(DP.glob("*/*.docx")) + [
    CORPUS / "spike1" / "pack" / "consulting_agreement.docx",
    CORPUS / "spike2" / "template" / "template.docx",
    CORPUS / "issue16" / "issue16_repro.docx",
    CE / "p1_src_2.docx",
    CE / "p11_src.docx",
    CE / "p2b_src.docx",
]


def strict_env():
    from jinja2 import StrictUndefined
    from jinja2.sandbox import ImmutableSandboxedEnvironment

    return ImmutableSandboxedEnvironment(autoescape=True, undefined=StrictUndefined)


def text_of(docx: Path, part: str) -> str:
    with zipfile.ZipFile(docx) as z:
        root = ET.fromstring(z.read(part))
    return "|".join(
        "".join(t.text or "" for t in p.iter(W + "t")) for p in root.iter(W + "p")
    )


def rebuild(src: Path, dst: Path, replace: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w") as zout:
        for item in zin.infolist():
            data = replace.get(item.filename)
            zout.writestr(item.filename, data if data is not None else zin.read(item))
    return dst


def base(path: Path):
    from docxtpl import DocxTemplate

    return DocxTemplate(str(path))


# ----------------------------------------------------------- the vendored copy


@pytest.mark.req("ENG-20")
def test_the_vendored_releases_are_the_ones_under_test():
    import docx
    import docxtpl

    pins = {
        p["name"]: p["version"]
        for p in tomllib.loads((REPO / "vendor" / "VERSIONS.toml").read_text())[
            "package"
        ]
    }
    vendor = str(REPO / "vendor") + "/"
    assert docxtpl.__file__.startswith(vendor) and docx.__file__.startswith(vendor)
    assert docxtpl.__version__ == pins["docxtpl"] == "0.20.2"
    assert docx.__version__ == pins["python-docx"] == "1.2.0"
    av = adapter.available()
    assert av.can_read and av.can_render and not av.missing
    assert av.versions["docxtpl"] == "0.20.2"


@pytest.mark.req("ENG-20")
def test_the_surface_the_adapter_names_exists():
    """Every docxtpl/python-docx name the adapter touches, with the argument
    shapes it calls them with."""
    import inspect

    from docx.opc.constants import RELATIONSHIP_TYPE
    from docx.opc.oxml import parse_xml  # noqa: F401
    from docx.opc.package import OpcPackage
    from docxtpl import DocxTemplate

    for name, params in {
        "patch_xml": ["self", "src_xml"],
        "render_xml_part": ["self", "src_xml", "part", "context", "jinja_env"],
        "render_properties": ["self", "context", "jinja_env"],
        "render_footnotes": ["self", "context", "jinja_env"],
        "render": ["self", "context", "jinja_env", "autoescape"],
        "save": ["self", "filename", "args", "kwargs"],
        "xml_to_string": ["self", "xml", "encoding"],
    }.items():
        assert list(inspect.signature(getattr(DocxTemplate, name)).parameters) == params
    assert hasattr(OpcPackage, "iter_parts") and hasattr(OpcPackage, "part_related_by")
    assert RELATIONSHIP_TYPE.CORE_PROPERTIES.endswith("/core-properties")
    cls = adapter._template_class()
    assert issubclass(cls, DocxTemplate)
    overridden = {
        n for n in vars(cls) if callable(getattr(cls, n)) and not n.startswith("__")
    }
    assert overridden == {"patch_xml", "render_footnotes", "render_properties"}


# ------------------------------------------------- relied on: pre-processing


@pytest.mark.req("ENG-20", "ENG-1")
def test_patch_xml_joins_split_runs_and_straightens_quotes():
    """d1 (tag split across 4 runs) and d4 (curly quotes in a tag)."""
    with zipfile.ZipFile(DP / "d1_split_runs/d1_split_runs.docx") as z:
        d1 = adapter.patch_xml(z.read("word/document.xml").decode())
    with zipfile.ZipFile(DP / "d4_smart_quotes/d4_smart_quotes.docx") as z:
        raw4 = z.read("word/document.xml").decode()
    d4 = adapter.patch_xml(raw4)
    tags1 = re.findall(r"\{\{.*?\}\}|\{%.*?%\}", d1)
    assert tags1 and all("<" not in t for t in tags1)
    assert "“" in raw4 or "”" in raw4
    tags4 = re.findall(r"\{%.*?%\}", d4)
    assert tags4 and not any(q in t for t in tags4 for q in "“”‘’")


@pytest.mark.req("ENG-20", "ENG-1")
@pytest.mark.parametrize("probe,before", [("d2_p_tags", 7), ("d3_tr_tags", 7)])
def test_patch_xml_replaces_whole_paragraphs_and_rows(probe, before):
    """{%p %} and {%tr %} remove their paragraph / row (DESIGN §4.2: the
    reason markers go in before patching)."""
    with zipfile.ZipFile(DP / probe / f"{probe}.docx") as z:
        raw = z.read("word/document.xml").decode()
    count = re.compile(r"<w:p(?=[\s>/])")
    assert len(count.findall(raw)) == before
    patched = adapter.patch_xml(raw)
    assert len(count.findall(patched)) == 3
    assert "{%p" not in patched and "{%tr" not in patched


@pytest.mark.req("ENG-20", "ENG-15")
@pytest.mark.parametrize("path", PROBES, ids=lambda p: p.stem)
def test_reader_text_parses_like_what_docxtpl_renders(path, monkeypatch):
    """For every rendered part, the Jinja AST of the reader's compile-time
    text equals the AST of the XML docxtpl actually hands to Jinja (spied on
    render_xml_part), ignoring template data and line numbers."""
    from jinja2 import ChainableUndefined, nodes
    from jinja2.sandbox import SandboxedEnvironment

    source = adapter.read_template(path)
    env = SandboxedEnvironment(autoescape=True, undefined=ChainableUndefined)
    for part in source.parts:
        for f in env.parse(part.text).find_all(nodes.Filter):
            env.filters.setdefault(f.name, lambda v, *a, **k: v)
        for c in env.parse(part.text).find_all(nodes.Call):
            if isinstance(c.node, nodes.Name):
                env.globals[c.node.name] = lambda *a, **k: ""
    seen: dict[str, str] = {}
    cls = adapter._template_class()
    from docxtpl import DocxTemplate

    def spy(self, src_xml, part, context, jinja_env=None):
        seen[str(part.partname).lstrip("/")] = src_xml
        return DocxTemplate.render_xml_part(self, src_xml, part, context, jinja_env)

    monkeypatch.setattr(cls, "render_xml_part", spy)
    tpl = cls(str(path))
    tpl.render({}, env, autoescape=True)

    def sig(node):
        if isinstance(node, nodes.TemplateData):
            return None
        if isinstance(node, nodes.Node):
            out = tuple((f, sig(getattr(node, f))) for f in node.fields)
            if isinstance(node, nodes.Output) and out == (("nodes", ()),):
                return None
            return (type(node).__name__, out)
        if isinstance(node, list):
            return tuple(x for x in (sig(i) for i in node) if x is not None)
        return node

    rendered = [p for p in source.parts if p.rendered and p.story is not Story.DOCPROPS]
    assert {p.part for p in rendered} == set(seen)
    compared = 0
    for part in rendered:
        mine = sig(env.parse(part.text))
        assert mine == sig(env.parse(seen[part.part])), part.part
        compared += len(list(env.parse(part.text).find_all(nodes.Name)))
    assert compared > 0


# ---------------------------------------------- relied on: render's sequence


@pytest.mark.req("ENG-20", "ENG-3")
def test_render_calls_each_override_exactly_once(tmp_path, monkeypatch):
    cls = adapter._template_class()
    calls = {"render_footnotes": 0, "render_properties": 0}
    for name in calls:
        real = getattr(cls, name)

        def counted(self, *a, _real=real, _name=name, **k):
            calls[_name] += 1
            return _real(self, *a, **k)

        monkeypatch.setattr(cls, name, counted)
    adapter.render(
        CE / "p1_src_2.docx", {"party": "A"}, strict_env(), tmp_path / "o.docx"
    )
    assert calls == {"render_footnotes": 1, "render_properties": 1}


@pytest.mark.req("ENG-20", "ENG-3")
def test_footnotes_are_a_blob_part_and_render_sets_autoescape():
    """The footnote override writes ``part._blob``: that works only while
    python-docx loads footnotes as a generic (non-XML) Part. docxtpl's
    render(autoescape=True) sets ``env.autoescape`` on the env it is given."""
    from docx.opc.part import Part, XmlPart

    from jinja2.sandbox import ImmutableSandboxedEnvironment

    tpl = base(CE / "p1_src_1.docx")
    env = ImmutableSandboxedEnvironment(autoescape=False)
    tpl.render({"party": "A"}, env, autoescape=True)
    assert env.autoescape is True
    foot = [
        p
        for p in tpl.docx.part.package.iter_parts()
        if p.content_type == adapter.FOOTNOTES_CT
    ]
    assert len(foot) == 1
    assert isinstance(foot[0], Part) and not isinstance(foot[0], XmlPart)


@pytest.mark.req("ENG-20")
def test_header_renders_once_per_relationship(tmp_path):
    """P11 against the base class: a footer shared by two sections is
    rendered once (the manifest's 'rendered twice' is contradicted by
    probe11_log.txt; this asserts the logged behaviour)."""
    tpl = base(CE / "p11_src.docx")
    tpl.render({"party": "Acme {{ 7*7 }} Ltd"}, strict_env(), autoescape=True)
    tpl.save(str(tmp_path / "o.docx"))
    assert text_of(tmp_path / "o.docx", "word/footer1.xml") == "Ref Acme {{ 7*7 }} Ltd"


@pytest.mark.req("ENG-20", "ENG-3")
def test_answers_are_escaped_and_newlines_become_breaks(tmp_path):
    """Autoescape protects the XML; resolve_listing turns ``\\n`` in an answer
    into ``<w:br/>`` (multiline fields rely on it)."""
    out = tmp_path / "o.docx"
    adapter.render(CE / "p1_src_1.docx", {"party": "A & B\nC"}, strict_env(), out)
    with zipfile.ZipFile(out) as z:
        body = z.read("word/document.xml").decode()
    assert "A &amp; B</w:t><w:br/>" in body


@pytest.mark.req("ENG-20")
def test_python_docx_core_property_access():
    """part_related_by raises KeyError without a core part (the adapter's
    guard); the string setters refuse more than 255 characters."""
    from docx import Document
    from docx.opc.constants import RELATIONSHIP_TYPE as RT

    doc = Document(str(CE / "p1_src_1.docx"))
    doc.part.package.part_related_by(RT.CORE_PROPERTIES)
    with pytest.raises(ValueError):
        doc.core_properties.title = "x" * 256
    assert doc.core_properties.comments == ""  # dc:description


# ------------------------------------------------------------- pinned quirks


@pytest.mark.req("ENG-20", "ENG-3")
def test_quirk_footnotes_render_once_per_section(tmp_path):
    """Upstream: two sections => the answer in a footnote is evaluated (P1)."""
    tpl = base(CE / "p1_src_2.docx")
    tpl.render({"party": "Acme {{ 7*7 }} Ltd"}, strict_env(), autoescape=True)
    tpl.save(str(tmp_path / "o.docx"))
    assert (
        text_of(tmp_path / "o.docx", "word/footnotes.xml") == "Signed for Acme 49 Ltd"
    )


def _titled(tmp_path: Path) -> Path:
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/'
        'metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/">'
        "<dc:title>{{ party }}</dc:title><cp:keywords>{{ party }}</cp:keywords>"
        "</cp:coreProperties>"
    ).encode()
    return rebuild(
        CE / "p1_src_1.docx", tmp_path / "t.docx", {"docProps/core.xml": xml}
    )


@pytest.mark.req("ENG-20", "ENG-3")
def test_quirk_properties_double_escape_and_only_six_render(tmp_path):
    from docxtpl import DocxTemplate

    tpl = base(_titled(tmp_path))
    tpl.render({"party": "Smith & Sons"}, strict_env(), autoescape=True)
    tpl.save(str(tmp_path / "o.docx"))
    with zipfile.ZipFile(tmp_path / "o.docx") as z:
        raw = z.read("docProps/core.xml").decode()
    assert "<dc:title>Smith &amp;amp; Sons</dc:title>" in raw
    assert "<cp:keywords>{{ party }}</cp:keywords>" in raw
    # The six are exactly what upstream's render_properties lists.
    import inspect

    src = inspect.getsource(DocxTemplate.render_properties)
    listed = re.findall(r'^\s+"(\w+)",', src, flags=re.M)
    assert tuple(f"core:{p}" for p in listed) == RENDERED_PROPERTIES


@pytest.mark.req("ENG-20", "ENG-15")
def test_quirk_endnotes_and_comments_are_not_rendered(tmp_path):
    tpl = base(WE / "notes_and_comments" / "p6_src.docx")
    tpl.render({"party": "Helios"}, strict_env(), autoescape=True)
    tpl.save(str(tmp_path / "o.docx"))
    out = tmp_path / "o.docx"
    assert "{{ party }}" in text_of(out, "word/endnotes.xml")
    assert "{{ party }}" in text_of(out, "word/comments.xml")
    assert text_of(out, "word/document.xml") == "Body Helios"


@pytest.mark.req("ENG-20", "ENG-15", "D8")
def test_quirk_variable_finder_misses_footnotes_and_endnotes(tmp_path):
    """Why the compiler walks the reader's parts instead (DESIGN §16 item 3)."""
    with zipfile.ZipFile(CE / "p1_src_1.docx") as z:
        foot = z.read("word/footnotes.xml").decode()
    path = rebuild(
        CE / "p1_src_1.docx",
        tmp_path / "fn.docx",
        {"word/footnotes.xml": foot.replace("{{ party }}", "{{ fn_only }}").encode()},
    )
    assert base(path).get_undeclared_template_variables() == {"party"}
    assert base(CE / "p11b_src.docx").get_undeclared_template_variables() == {
        "body_only"
    }
    source = adapter.read_template(path)
    names = set()
    from jinja2 import meta

    for part in source.parts:
        if part.rendered:
            names |= meta.find_undeclared_variables(strict_env().parse(part.text))
    assert names == {"party", "fn_only"}


# ------------------------------------- pinned quirks: answers and look-alikes


CC = WE / "control_characters"
LA = WE / "tag_lookalikes"


def _body_xml(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        return z.read("word/document.xml").decode()


@pytest.mark.req("ENG-20", "ENG-3", "ENG-6")
@pytest.mark.parametrize(
    "value,expect",
    [
        ("a\tb", "<w:tab/>"),  # a tab becomes a tab run
        ("a\fb", '<w:br w:type="page"/>'),  # a form feed becomes a page break
    ],
)
def test_quirk_resolve_listing_turns_controls_into_structure(tmp_path, value, expect):
    """P3b/P3c: resolve_listing runs on every w:t, not only Listing values.
    The A1 normaliser (DESIGN §8.4) exists because of this."""
    out = tmp_path / "o.docx"
    adapter.render(CC / "p3c_src.docx", {"a": value}, strict_env(), out)
    assert expect in _body_xml(out)


@pytest.mark.req("ENG-20", "ENG-3", "ENG-6")
def test_quirk_bell_splits_a_numbered_paragraph(tmp_path):
    out = tmp_path / "o.docx"
    adapter.render(CC / "p3c_src.docx", {"a": "X\aY"}, strict_env(), out)
    assert len(re.findall(r"<w:p[ >]", _body_xml(out))) == 2


@pytest.mark.req("ENG-20", "ENG-3", "ENG-6")
def test_quirk_vertical_tab_is_invalid_xml_and_fails_the_render(tmp_path):
    """P3: \\x0b reaching a footer breaks the XML parse; the adapter turns it
    into a RenderError and leaves no output (normalise upstream instead)."""
    from coquill_engine.errors import RenderError

    out = tmp_path / "o.docx"
    with pytest.raises(RenderError):
        adapter.render(CC / "p3_src.docx", {"a": "Line1\x0bLine2"}, strict_env(), out)
    assert not out.exists()


@pytest.mark.req("ENG-20", "ENG-2")
@pytest.mark.parametrize("probe", ["p4_endash_ws", "p4_emdash", "p4_smart_in_filter"])
def test_quirk_lookalike_characters_are_syntax_errors(tmp_path, probe):
    """P4: an en/em dash inside a tag is a Jinja syntax error; a curly quote
    in a filter argument is straightened and the unknown filter fails."""
    from coquill_engine.errors import RenderError

    out = tmp_path / "o.docx"
    with pytest.raises(RenderError):
        adapter.render(
            LA / f"{probe}.docx",
            {"a": 1, "b": 1, "y": True, "d": "x"},
            strict_env(),
            out,
        )
    assert not out.exists()


@pytest.mark.req("ENG-20", "ENG-2")
@pytest.mark.parametrize(
    "probe,expect",
    [
        ("p4_fullwidth_brace", "｛｛ x ｝｝"),  # not a tag at all
        ("p4_nbsp", "X"),
        ("p4_ellipsis", "X…"),
        ("p4_nbsp_in_block", "Y"),
    ],
)
def test_quirk_lookalikes_that_render(tmp_path, probe, expect):
    out = tmp_path / "o.docx"
    adapter.render(LA / f"{probe}.docx", {"x": "X", "y": True}, strict_env(), out)
    assert text_of(out, "word/document.xml") == expect


@pytest.mark.req("ENG-20", "ENG-17")
def test_quirk_p_if_over_a_whole_cell_leaves_it_empty(tmp_path):
    """P5a: {%p if %} around every paragraph of a cell, false, leaves a
    <w:tc> with no <w:p> (corrupt per ISO 29500; DOC007 and check_output)."""
    out = tmp_path / "o.docx"
    adapter.render(
        WE / "structural_corruption" / "p5a_src.docx", {"y": False}, strict_env(), out
    )
    root = ET.fromstring(_body_xml(out))
    cells = list(root.iter(W + "tc"))
    assert len(cells) == 1 and cells[0].find(W + "p") is None


@pytest.mark.req("ENG-20", "ENG-17")
def test_quirk_tag_join_deletes_anchors_inside_a_split_tag():
    """P9: patch_xml deletes the comment and bookmark starts that sat inside
    a split tag and keeps their ends; the reader's facts, gathered before
    patching, still hold them at a position inside the tag (DOC006)."""
    path = WE / "structural_corruption" / "p9_src.docx"
    patched = adapter.patch_xml(_body_xml(path))
    assert "commentRangeStart" not in patched and "bookmarkStart" not in patched
    assert "commentRangeEnd" in patched and "bookmarkEnd" in patched
    facts = adapter.read_template(path).parts[0].paragraphs[0]
    tag = re.search(r"\{\{.*?\}\}", facts.raw_text).span()
    inside = [a for a in facts.anchors if tag[0] < a["pos"] < tag[1]]
    assert {a["kind"] for a in inside} == {"comment", "bookmark"}
    assert any(a.get("name") == "ClauseA" for a in inside)


@pytest.mark.req("ENG-20", "ENG-3")
def test_quirk_patch_xml_leaves_amp_entities_inside_tags():
    """Upstream unescapes &lt;/&gt; inside tags but not &amp;/&quot;/&apos;
    (verifier F3); the adapter's patch unescapes them exactly once."""
    from docxtpl import DocxTemplate

    xml = (
        "<w:p><w:r><w:t>{% if t == 'R&amp;D' %}x{% endif %} {{ a &lt; b }}"
        " {{ '&amp;quot;' }} A&amp;B</w:t></w:r></w:p>"
    )
    upstream = DocxTemplate.patch_xml(DocxTemplate.__new__(DocxTemplate), xml)
    assert "'R&amp;D'" in upstream and "a < b" in upstream
    ours = adapter.patch_xml(xml)
    assert "'R&D'" in ours
    assert "{{ '&quot;' }}" in ours  # once, not twice
    assert "A&amp;B" in ours  # text outside tags stays XML
