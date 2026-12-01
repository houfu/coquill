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


def load(text: str, *, where: str = "") -> Any:
    """Parse YAML with ``yaml.BaseLoader`` (all scalars are ``str``; empty
    values are ``""``). Raises ``yaml.YAMLError`` to the caller, who turns it
    into OVL001 / GrammarError with the line.

    A mapping that gives one key twice, at any depth (inside list items too),
    raises :class:`~coquill_engine.errors.DuplicateKey` (an ``InputRefused``,
    exit 5) with the key and both lines: YAML would otherwise keep the last
    and silently drop the first (DESIGN §21 "Duplicate keys"). YAML merge
    keys (``<<``) are not part of any CoQuill file and get no special meaning:
    BaseLoader keeps ``<<`` as an ordinary key."""
    import yaml

    from coquill_engine.errors import DuplicateKey

    class _Loader(yaml.BaseLoader):
        def construct_mapping(self, node, deep=False):  # type: ignore[override]
            seen: dict[Any, int] = {}
            for key_node, _value in node.value:
                key = self.construct_object(key_node, deep=deep)
                try:
                    first = seen.get(key)
                except TypeError:  # an unhashable key: BaseLoader refuses it later
                    continue
                line = key_node.start_mark.line + 1
                if first is not None:
                    raise DuplicateKey(str(key), line, first, where=where)
                seen[key] = line
            return super().construct_mapping(node, deep=deep)

    return yaml.load(text, Loader=_Loader)  # noqa: S506 - BaseLoader builds no objects


def load_json(text: str, *, where: str = "", parse_float: Any = None) -> Any:
    """Parse a user- or model-supplied JSON document with the same judgement
    as :func:`load`: an object that gives one key twice, at any depth, raises
    :class:`~coquill_engine.errors.DuplicateKey` (exit 5) naming the key and
    ``where`` (JSON gives no line, so ``line`` is None). Invalid JSON raises
    ``ValueError`` (``json.JSONDecodeError``) to the caller, as before.
    ``parse_float`` is passed to ``json.loads`` (fill uses ``Decimal``)."""
    import json

    from coquill_engine.errors import DuplicateKey

    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key, value in items:
            if key in out:
                raise DuplicateKey(key, None, None, where=where)
            out[key] = value
        return out

    return json.loads(text, object_pairs_hook=pairs, parse_float=parse_float)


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
