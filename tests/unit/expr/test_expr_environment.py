"""expr.environment: the one sandboxed environment (ENG-3; DESIGN §5, R4)."""

from __future__ import annotations

import pytest

from coquill_engine.expr.environment import ALLOWED_TESTS, make_environment


@pytest.mark.req("ENG-3", "D4", "D5")
def test_configuration():
    from jinja2 import StrictUndefined
    from jinja2.sandbox import ImmutableSandboxedEnvironment

    from coquill_engine.values.filters import FILTERS

    env = make_environment()
    assert isinstance(env, ImmutableSandboxedEnvironment)
    assert env.autoescape is True
    assert env.undefined is StrictUndefined
    assert set(env.filters) == set(FILTERS)
    assert set(env.tests) == set(ALLOWED_TESTS) == set()
    assert dict(env.globals) == {}
    for purpose in ("render", "compile", "evaluate"):
        make_environment(purpose=purpose)
    with pytest.raises(ValueError):
        make_environment(purpose="other")


@pytest.mark.req("ENG-3", "D4")
def test_values_escaped_and_tag_syntax_in_an_answer_renders_literally():
    env = make_environment()
    out = env.from_string("<w:t>{{ party }}</w:t>").render(
        party="Smith & Sons <UK> Ltd {{ 7*7 }} {% if x %} {# c #}"
    )
    assert out == (
        "<w:t>Smith &amp; Sons &lt;UK&gt; Ltd {{ 7*7 }} {% if x %} {# c #}</w:t>"
    )


@pytest.mark.req("ENG-3", "D5")
def test_missing_value_stops_the_render():
    from jinja2.exceptions import UndefinedError

    with pytest.raises(UndefinedError):
        make_environment().from_string("{{ missing }}").render()


@pytest.mark.req("ENG-3")
@pytest.mark.parametrize(
    "src,ctx",
    [
        ("{{ x.__class__.__mro__ }}", {"x": "a"}),
        ("{{ f.__globals__ }}", {"f": lambda: None}),
        ("{{ xs.append(1) }}", {"xs": [1]}),  # immutable sandbox: no mutation
        ("{{ d.update(a=1) }}", {"d": {}}),
    ],
)
def test_sandbox_refuses_python_internals_and_mutation(src, ctx):
    from jinja2.exceptions import SecurityError

    with pytest.raises(SecurityError):
        make_environment().from_string(src).render(**ctx)


@pytest.mark.req("ENG-3")
def test_no_default_filters_tests_or_globals():
    from jinja2.exceptions import TemplateError, UndefinedError

    env = make_environment()
    for src in ("{{ x|round }}", "{% if x is defined %}{% endif %}"):
        # unknown filter: refused at compile; unknown test inside an if:
        # refused when reached (why the compiler makes it TPL020)
        with pytest.raises(TemplateError):
            env.from_string(src).render(x=1)
    with pytest.raises(UndefinedError):
        env.from_string("{{ range(3) }}").render()
    with pytest.raises(UndefinedError):
        env.from_string("{{ cycler }}").render()
