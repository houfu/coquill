"""AUT-14 naming lint (NAM001-NAM005). Owner: WP-H (proposal & naming).

Pure functions over names; stdlib only (difflib for near-duplicates).
"""

from __future__ import annotations

from coquill_engine.schema.compiled import FieldSpec
from coquill_engine.schema.lint import Finding
from coquill_engine.errors import not_implemented

#: Role prefixes recognised for parties (report 14 item 10).
PARTY_ROLES = (
    "customer",
    "provider",
    "supplier",
    "client",
    "consultant",
    "contractor",
    "discloser",
    "recipient",
    "employer",
    "employee",
    "landlord",
    "tenant",
    "buyer",
    "seller",
    "licensor",
    "licensee",
    "lender",
    "borrower",
    "company",
)
#: The fixed party attribute set.
PARTY_ATTRIBUTES = (
    "name",
    "entity_type",
    "jurisdiction",
    "registration_no",
    "address",
    "signatory_name",
    "signatory_title",
    "email",
)


def lint_names(
    fields: dict[str, FieldSpec], *, library_names: set[str] | None = None
) -> list[Finding]:
    """NAM001 positional (``party1_name``, ``party_2_*``), NAM002 near-duplicates
    within the pack and against ``library_names`` (normalised edit ratio >= 0.85
    after removing underscores; ``client_name`` vs ``customer_name`` flagged by
    a synonym table), NAM003 style, NAM004 boolean prefix, NAM005 attributes."""
    raise not_implemented("lint_names")


def suggest_name(name: str) -> str | None:
    """A role-based replacement for a positional name, or None."""
    raise not_implemented("suggest_name")
