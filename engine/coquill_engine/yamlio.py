"""The only YAML reader/writer of the engine. FROZEN (DESIGN.md §8.6).

Every YAML the engine reads (overlay, answers files, authoring bodies, plans,
migrate input) goes through :func:`load`. It uses PyYAML's ``BaseLoader``, so
every scalar arrives as ``str``: ``No`` stays "No", ``1.10`` stays "1.10",
``012`` stays "012", ``12:30`` stays "12:30", ``2026-12-10`` stays a string,
and mapping keys like ``yes``/``no`` stay strings. Values then go through
``values.parse.parse_value``; structural overlay settings go through
:func:`to_bool` / :func:`to_int`, which accept only the canonical spellings.

Vendored PyYAML is imported inside functions (import rule R1).
"""

from __future__ import annotations

from typing import Any

from coquill_engine.errors import OverlayInvalid


def load(text: str) -> Any:
    """Parse YAML with ``yaml.BaseLoader`` (all scalars are ``str``; empty
    values are ``""``). Raises ``yaml.YAMLError`` to the caller, who turns it
    into OVL001 / GrammarError with the line."""
    import yaml

    return yaml.load(
        text, Loader=yaml.BaseLoader
    )  # noqa: S506 - BaseLoader builds no objects


def dump(obj: Any) -> str:
    """Block-style YAML, keys in insertion order, every string quoted when a
    YAML 1.1 resolver would otherwise retype it on a non-Base reader."""
    import yaml

    class _Dumper(yaml.SafeDumper):
        pass

    def _str(dumper: Any, data: str) -> Any:
        style = None
        if data == "" or data.lower() in _RETYPED or _looks_typed(data):
            style = '"'
        return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)

    _Dumper.add_representer(str, _str)
    return yaml.dump(
        obj,
        Dumper=_Dumper,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
    )


_RETYPED = frozenset({"yes", "no", "y", "n", "on", "off", "true", "false", "null", "~"})


def _looks_typed(s: str) -> bool:
    import re

    return bool(re.fullmatch(r"[-+]?[0-9][0-9_:.,eE+-]*", s))


def to_bool(value: Any, *, where: str) -> bool:
    """Structural booleans: only ``true``/``false`` (case-insensitive)."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.lower() in ("true", "false"):
        return value.lower() == "true"
    raise OverlayInvalid(f"{where}: expected true or false, got {value!r}")


def to_int(value: Any, *, where: str) -> int:
    """Structural integers: ASCII digits only."""
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str) and value.isascii() and value.isdigit():
        return int(value)
    raise OverlayInvalid(f"{where}: expected a whole number, got {value!r}")
