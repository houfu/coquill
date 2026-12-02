"""Every lint registry entry must format without raising, with or without data."""

import pytest

from coquill_engine.lint import registry


@pytest.mark.req("ENG-2")
@pytest.mark.parametrize("code", sorted(registry.REGISTRY))
def test_entry_formats_with_no_data(code):
    entry = registry.REGISTRY[code]
    finding = registry.make(code)
    assert finding.message
    # Literal Jinja braces in the text survive as single braces.
    assert "{{%" not in finding.message
    if entry.fix:
        assert "{{%" not in (finding.fix or "")


@pytest.mark.req("ENG-2")
@pytest.mark.parametrize("code", sorted(registry.REGISTRY))
def test_entry_text_is_a_valid_format_string(code):
    entry = registry.REGISTRY[code]

    class Any(dict):
        def __missing__(self, key):
            return 0.5

    entry.message.format_map(Any())
    if entry.fix:
        entry.fix.format_map(Any())


@pytest.mark.req("ENG-2")
def test_tpl021_fix_names_the_paragraph_tag():
    assert "{%p ... %}" in registry.make("TPL021").fix
