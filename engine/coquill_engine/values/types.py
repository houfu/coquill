"""Type set, canonical forms and short codes (DESIGN.md §8.1)."""

from __future__ import annotations

from coquill_engine.schema.common import FieldType

#: Short codes used in the field index.
SHORT = {
    FieldType.TEXT: "",
    FieldType.TEXT_BLOCK: "blk",
    FieldType.NUMBER: "num",
    FieldType.MONEY: "money",
    FieldType.DATE: "date",
    FieldType.BOOLEAN: "bool",
    FieldType.CHOICE: "choice",
    FieldType.EMAIL: "email",
    FieldType.LIST: "list",
}

#: Name suffix -> inferred type (AUT-14 suffix rule; lowest precedence).
SUFFIX_TYPES = (
    ("_date", FieldType.DATE),
    ("_amount", FieldType.MONEY),
    ("_value", FieldType.MONEY),
    ("_email", FieldType.EMAIL),
)
BOOLEAN_PREFIXES = ("is_", "has_", "include_")

MAX_VALUE_CHARS = 200_000
