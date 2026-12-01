"""Generate coquill/skills/coquill/references/template-language.md.

The reference is built from the engine itself: the filter set from
``coquill_engine.values.filters.FILTERS`` (each example is computed by calling
the filter, so it cannot drift) and every lint code from
``coquill_engine.lint.registry.REGISTRY``. A build test asserts the checked-in
file equals this script's output.

Usage:
    python tools/gen_template_language.py          # write the file
    python tools/gen_template_language.py --check  # exit 1 if it is stale
"""

from __future__ import annotations

import datetime as dt
import sys
from decimal import Decimal
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "coquill" / "skills" / "coquill" / "references" / "template-language.md"
for p in (REPO / "engine", REPO / "vendor"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from coquill_engine.lint.registry import REGISTRY  # noqa: E402
from coquill_engine.values.filters import FILTERS  # noqa: E402

_DATE = dt.date(2026, 12, 5)
_MONEY = {"amount": "48000.00", "currency": "SGD"}

#: filter -> (template snippet, input description, call args, kwargs)
EXAMPLES: dict[str, tuple[str, object, tuple, str]] = {
    "date": (
        '{{ effective_date|date("d MMMM yyyy") }}',
        _DATE,
        ("d MMMM yyyy",),
        "date 2026-12-05",
    ),
    "iso": ("{{ effective_date|iso }}", _DATE, (), "date 2026-12-05"),
    "money": ("{{ fee|money }}", _MONEY, (), "money SGD 48000"),
    "in_words": ('{{ fee|in_words("money") }}', _MONEY, ("money",), "money SGD 48000"),
    "ordinal": ("{{ loop.index|ordinal }}", 3, (), "3"),
    "plural": (
        '{{ parties|plural("party", "parties") }}',
        2,
        ("party", "parties"),
        "2",
    ),
    "join": (
        '{{ names|join(", ", " and ") }}',
        ["Ann", "Ben", "Cy"],
        (", ", " and "),
        "list Ann, Ben, Cy",
    ),
    "length": ("{{ milestones|length }}", ["a", "b"], (), "list of 2"),
    "slug": ("{{ client_name|slug }}", "Baker & Finch LLP", (), "text"),
    "upper": ("{{ client_name|upper }}", "Baker & Finch", (), "text"),
    "lower": ("{{ client_name|lower }}", "Baker & Finch", (), "text"),
    "title": ("{{ city|title }}", "kuala lumpur", (), "text"),
    "capitalize": ("{{ role|capitalize }}", "the consultant", (), "text"),
    "trim": ("{{ note|trim }}", "  spaced  ", (), "text"),
}

SYNTAX = """\
## Supported syntax

| Supported | Notes |
|---|---|
| `{{ name }}` | A field. Its type comes from how the template uses it, or from `coquill.yaml` |
| `{{ item.attr }}` inside `{% for item in list %}` | Item fields of a list |
| `{% if %}` / `{% elif %}` / `{% else %}` / `{% endif %}`, nested | Warning beyond three levels (TPL010) |
| `and`, `or`, `not`, `==`, `!=`, `<`, `<=`, `>`, `>=`, `in [...]` | Comparisons on numbers and dates compare values, not text |
| `{% for x in list %}` with `loop.index`, `loop.first`, `loop.last` | `loop.*` is never asked. One level of loop only (TPL011) |
| `{%p ... %}`, `{%tr ... %}`, `{%tc ... %}` and `{%- -%}` | Paragraph, table-row and table-cell tags remove their own paragraph, row or cell |
| The filters below | Any other filter is an error (TPL006) |

Rejected, with a location and a fix: `{% set %}`, macros, `include`/`import`/`extends`, function calls,
`for k, v in d.items()`, `for ... else`, arithmetic (declare a computed value in `coquill.yaml`
instead), tests such as `is defined`, subscripts, and any filter outside the set.

How a field's type is read: compared with quoted words, it is a choice (with an automatic `other`
when no else-branch value is declared); iterated, a list; a date or money filter makes it a date or
money; a name starting `is_`, `has_` or `include_` is yes/no; a field used only as a yes/no test is
yes/no; anything else is text. `coquill.yaml` can narrow a type (text to date, say) but not contradict
the template.

Three rules that surprise. An optional field the user leaves out compares false with everything
except the empty string, so `{% if x == '' %}` is the test for "not given" and `{% if x != '' %}` for
"given"; neither says anything about the type of `x`. A filter's result is text (only `length` is a
number), so compare `x|date('yyyy')` with `'2026'`, not `2026`. In a computed value, `+` joins text
only when a quoted string is among its parts; otherwise every field in it needs a number, money or
date type in `coquill.yaml` (OVL017).
"""


def _filters() -> str:
    missing = sorted(set(FILTERS) - set(EXAMPLES))
    extra = sorted(set(EXAMPLES) - set(FILTERS))
    if missing or extra:
        raise SystemExit(
            f"filter examples out of date: missing {missing}, extra {extra}"
        )
    rows = [
        "## Filters",
        "",
        "| Filter | Example | Input | Prints |",
        "|---|---|---|---|",
    ]
    for name in sorted(FILTERS):
        snippet, value, args, described = EXAMPLES[name]
        result = FILTERS[name](value, *args)
        rows.append(
            f"| `{name}` | `{_cell(snippet)}` | {_cell(described)} | `{_cell(str(result))}` |"
        )
    rows.append("")
    rows.append(
        "Date formats use `d dd M MM MMM MMMM yy yyyy EEEE` and quoted literal text. "
        "`money` styles: `code` (default), `symbol`, `plain`, `whole`. "
        "`in_words` styles: `plain` (default), `money`. `ordinal` styles: `suffix` (default), `words`."
    )
    return "\n".join(rows) + "\n"


def _cell(text: str | None) -> str:
    return (text or "").replace("|", "\\|").replace("\n", " ")


def _codes() -> str:
    families = {
        "PCK": "Choosing the template file",
        "TPL": "Template language",
        "DOC": "Word structure",
        "OVL": "The overlay (coquill.yaml)",
        "NAM": "Naming",
        "OUT": "Checks on each generated document",
        "RUL": "Overlay rules",
        "SRC": "Authoring sources",
    }
    out = [
        "## Lint codes",
        "",
        "Severity: **error** stops compilation, **warning** is shown to the author, "
        "**note** is informational, **escalate** needs the user's recorded acknowledgement. "
        "`{name}`-style words in a message are filled in from the template.",
    ]
    for prefix, title in families.items():
        codes = sorted(c for c in REGISTRY if c.startswith(prefix))
        if not codes:
            continue
        out += [
            "",
            f"### {prefix}: {title}",
            "",
            "| Code | Severity | Title | Message | Fix |",
            "|---|---|---|---|---|",
        ]
        for code in codes:
            e = REGISTRY[code]
            out.append(
                f"| {code} | {e.severity.value} | {_cell(e.title)} | {_cell(e.message)} | {_cell(e.fix)} |"
            )
    return "\n".join(out) + "\n"


def render() -> str:
    head = (
        "# Template language reference\n\n"
        "Generated by `tools/gen_template_language.py` from the engine's lint registry and filter "
        "set. Do not edit by hand.\n\n"
    )
    return head + SYNTAX + "\n" + _filters() + "\n" + _codes()


def main(argv: list[str]) -> int:
    text = render()
    if "--check" in argv:
        current = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        if current != text:
            print(f"{OUT} is stale: run python tools/gen_template_language.py")
            return 1
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUT.relative_to(REPO)} ({len(text.encode())} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
