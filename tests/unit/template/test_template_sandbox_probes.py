"""ENG-3, A2's part: the code-execution probes of report 13
(``tests/corpus/word_engineering/code_execution/``) are refused at compile or
neutralised by the environment. Which, per probe:

| probe | where the payload is | outcome in v4 (A2) |
|---|---|---|
| p1_src_1, p1_src_2, p1b_src | answer (`party`), footnote + body | compile clean (field `party`); environment prints the answer literally in one pass. The *second* pass that evaluated it in v3 is docxtpl's footnote re-render, which C1 removes (render once). A second pass of `{{ 7*7 }}` would still give 49 in the sandbox; the `cycler...getcwd()` payload is refused (no globals; internals are SecurityError). |
| p11_src | answer, footer shared by two sections | as p1 (render-once is C1's) |
| p11b_src | endnote tag | `en_only` is never a field; DOC001 (word.structure) |
| p2_src | template body `cycler.__init__.__globals__.os.getcwd()` | refused at compile: TPL018; the environment also refuses it |
| p2b_src | none (ordinary loop, attribute, filter) | compiles with no TPL finding and renders normally in the sandbox |
"""

from __future__ import annotations

from pathlib import Path

import a2_fakes as F
import pytest

from coquill_engine.expr.environment import make_environment
from coquill_engine.template.compiler import compile_source

CE = (
    Path(__file__).resolve().parents[2]
    / "corpus"
    / "word_engineering"
    / "code_execution"
)

PAYLOAD_7 = "Acme {{ 7*7 }} Ltd"
PAYLOAD_CWD = "Acme {{ cycler.__init__.__globals__.os.getcwd() }} Ltd"

# probe -> paragraphs per part (as the §4.2 reader presents them)
PROBES = {
    "p1_src_1": {"body": ["Body {{ party }}"], "footnotes": ["Signed for {{ party }}"]},
    "p1_src_2": {"body": ["Body {{ party }}"], "footnotes": ["Signed for {{ party }}"]},
    "p1b_src": {"body": ["Body {{ party }}"], "footnotes": ["Signed for {{ party }}"]},
    "p11_src": {"body": ["Body"], "footer": ["Ref {{ party }}"]},
    "p11b_src": {
        "body": ["Body {{ body_only }}"],
        "endnotes": ["Endnote {{ en_only }}"],
    },
    "p2_src": {"body": ["Hello {{ cycler.__init__.__globals__.os.getcwd() }}"]},
    "p2b_src": {"body": ["{% for x in items %}{{ x.name|upper }};{% endfor %}"]},
}
EXPECTED = {
    "p1_src_1": (["party"], []),
    "p1_src_2": (["party"], []),
    "p1b_src": (["party"], []),
    "p11_src": (["party"], []),
    "p11b_src": (["body_only"], []),
    "p2_src": ([], ["TPL018"]),
    "p2b_src": (["items"], []),
}

_STORY = {
    "body": ("word/document.xml", F.Story.BODY, True),
    "footer": ("word/footer1.xml", F.Story.FOOTER, True),
    "footnotes": ("word/footnotes.xml", F.Story.FOOTNOTES, True),
    "endnotes": ("word/endnotes.xml", F.Story.ENDNOTES, False),
}


def fake(name: str):
    parts = []
    for key, paras in PROBES[name].items():
        part, story, rendered = _STORY[key]
        parts.append(F.part(paras, name=part, story=story, rendered=rendered))
    return F.source(*parts, path=f"{name}.docx")


def tpl(compiled) -> list[str]:
    return sorted(f.code for f in compiled.findings if f.code.startswith("TPL"))


@pytest.mark.req("ENG-3", "ENG-1")
@pytest.mark.parametrize("name", sorted(PROBES))
def test_code_execution_probe_compile(name):
    fields, codes = EXPECTED[name]
    c = compile_source(fake(name), None, pack_name=name, overlay_sha256=None)
    assert list(c.fields) == fields
    assert tpl(c) == codes


@pytest.mark.req("ENG-3")
@pytest.mark.parametrize("name", sorted(PROBES))
def test_code_execution_probe_compile_real_reader(name):
    from coquill_engine import word
    from coquill_engine.errors import DependencyMissing

    try:
        source = word.reader_for()(CE / f"{name}.docx")
    except DependencyMissing:  # pragma: no cover
        pytest.skip("Word reader not available")
    fields, codes = EXPECTED[name]
    c = compile_source(source, None, pack_name=name, overlay_sha256=None)
    assert list(c.fields) == fields
    assert tpl(c) == codes
    if name == "p11b_src":
        assert "DOC001" in [f.code for f in c.findings]


@pytest.mark.req("ENG-3", "D4")
@pytest.mark.parametrize("payload", [PAYLOAD_7, PAYLOAD_CWD])
def test_answer_payload_is_printed_literally_in_one_pass(payload):
    env = make_environment()
    out = env.from_string("Signed for {{ party }}").render(party=payload)
    assert out == "Signed for " + payload  # no &, <, > in these payloads


@pytest.mark.req("ENG-3")
def test_second_pass_shows_why_render_once_is_needed():
    """What the sandbox does and does not do if an answer is ever rendered as
    a template (docxtpl's footnote/shared-footer second pass, removed by C1)."""
    from jinja2.exceptions import SecurityError, UndefinedError

    env = make_environment()
    # arithmetic is not a sandbox matter: rendering twice would evaluate it
    assert env.from_string(PAYLOAD_7).render() == "Acme 49 Ltd"
    # the code-execution payload is refused: no globals, internals unsafe
    with pytest.raises((UndefinedError, SecurityError)):
        env.from_string(PAYLOAD_CWD).render()
    # ... even when a real Python object is in the context
    with pytest.raises(SecurityError):
        env.from_string("{{ x.__globals__.os }}").render(x=make_environment)


@pytest.mark.req("ENG-3")
def test_template_payload_refused_by_environment_too():
    from jinja2.exceptions import SecurityError, UndefinedError

    env = make_environment()
    with pytest.raises((SecurityError, UndefinedError)):
        env.from_string(PROBES["p2_src"]["body"][0]).render()


@pytest.mark.req("ENG-3")
def test_p2b_ordinary_template_renders_normally_in_the_sandbox():
    env = make_environment()
    out = env.from_string(PROBES["p2b_src"]["body"][0]).render(
        items=[{"name": "alpha"}, {"name": "beta"}]
    )
    assert out == "ALPHA;BETA;"
