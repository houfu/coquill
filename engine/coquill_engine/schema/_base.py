"""One serializer for every persisted or emitted shape. FROZEN.

``to_jsonable(obj)`` turns dataclasses, enums, tuples, Paths, Decimals and dates
into plain JSON values. ``from_jsonable(cls, data)`` rebuilds a dataclass from
such a dict, recursing on annotated dataclass / enum / list[...] / dict[str, ...]
/ Optional[...] fields. Unknown keys are rejected (a schema change must bump the
schema string), missing keys take the field default.

Keys are written in dataclass field order; ``dumps`` sorts nothing so files diff
cleanly. JSON is written with ``ensure_ascii=False`` and a trailing newline.
"""

from __future__ import annotations

import dataclasses
import datetime as _dt
import json
import sys
import typing
from decimal import Decimal
from enum import Enum
from pathlib import PurePath
from typing import Any, TypeVar

T = TypeVar("T")


def to_jsonable(obj: Any) -> Any:
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {
            f.name: to_jsonable(getattr(obj, f.name)) for f in dataclasses.fields(obj)
        }
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, dict):
        return {str(k): to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_jsonable(v) for v in obj]
    if isinstance(obj, PurePath):
        return obj.as_posix()
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, (_dt.date, _dt.datetime)):
        return obj.isoformat()
    return obj


def _hints(cls: type) -> dict[str, Any]:
    module = sys.modules.get(cls.__module__)
    return typing.get_type_hints(cls, vars(module) if module else None)


def _convert(tp: Any, value: Any) -> Any:
    if value is None:
        return None
    origin = typing.get_origin(tp)
    args = typing.get_args(tp)
    if origin is typing.Union or (
        sys.version_info >= (3, 10) and origin is __import__("types").UnionType
    ):
        non_none = [a for a in args if a is not type(None)]
        if len(non_none) == 1:
            return _convert(non_none[0], value)
        for cand in non_none:  # first dataclass/enum that accepts it wins
            try:
                return _convert(cand, value)
            except (TypeError, ValueError, KeyError):
                continue
        return value
    if origin in (list, tuple):
        inner = args[0] if args else Any
        return [_convert(inner, v) for v in value]
    if origin is dict:
        inner = args[1] if len(args) == 2 else Any
        return {k: _convert(inner, v) for k, v in value.items()}
    if isinstance(tp, type) and dataclasses.is_dataclass(tp):
        return from_jsonable(tp, value)
    if isinstance(tp, type) and issubclass(tp, Enum):
        return tp(value)
    return value


def from_jsonable(cls: type[T], data: dict[str, Any]) -> T:
    if not isinstance(data, dict):
        raise TypeError(
            f"{cls.__name__}: expected an object, got {type(data).__name__}"
        )
    hints = _hints(cls)
    names = {f.name for f in dataclasses.fields(cls)}  # type: ignore[arg-type]
    unknown = set(data) - names
    if unknown:
        raise KeyError(f"{cls.__name__}: unknown keys {sorted(unknown)}")
    kwargs = {k: _convert(hints.get(k, Any), v) for k, v in data.items()}
    return cls(**kwargs)


def dumps(obj: Any, *, indent: int | None = 1) -> str:
    return json.dumps(to_jsonable(obj), ensure_ascii=False, indent=indent) + "\n"


def loads(cls: type[T], text: str) -> T:
    return from_jsonable(cls, json.loads(text))
