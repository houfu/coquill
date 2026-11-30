"""AUT-14 naming lint (NAM001-NAM005). Owner: WP-B (DESIGN.md §2.2, §14).

Pure functions over names; stdlib only (difflib for near-duplicates).

The naming guide (report 14 item 10) in four rules:

* parties are named by their role in the document (``client_``, ``provider_``,
  ``discloser_`` ...), never by position (``party1_name``): NAM001;
* a party has a fixed attribute set (:data:`PARTY_ATTRIBUTES`): NAM005;
* names come from the document's own defined terms, and one thing has one
  name across a library (``client_name`` versus ``customer_name``): NAM002;
* lowercase snake_case of at most 30 characters (NAM003); booleans start
  ``is_``/``has_`` (``include_`` is accepted, as in ``values.types``): NAM004.

Who calls it: the compiler, for the names inside one pack; the lint runner,
for the cross-library NAM002 pass only (``library_names``).
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

from coquill_engine.lint.registry import make
from coquill_engine.schema.common import FieldType, SourceLocation
from coquill_engine.schema.compiled import FieldSpec
from coquill_engine.schema.lint import Finding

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

#: Near-duplicate threshold on the underscore-free names (DESIGN.md stub).
NEAR_RATIO = 0.85
#: Two differing words below this ratio are different words, not a typo
#: (``bank_account_name`` vs ``bank_account_number``; ``date`` vs ``data`` is 0.75).
WORD_RATIO = 0.7
MAX_NAME_CHARS = 30

#: Spellings that mean the same thing; each maps to the canonical spelling.
#: Role synonyms make ``client_name``/``customer_name`` a near-duplicate pair.
_ROLE_SYNONYMS = {
    "customer": "client",
    "vendor": "provider",
    "supplier": "provider",
    "service_provider": "provider",
    "disclosing_party": "discloser",
    "receiving_party": "recipient",
    "lessor": "landlord",
    "lessee": "tenant",
    "purchaser": "buyer",
    "vendee": "buyer",
}
_ATTRIBUTE_SYNONYMS = {
    "full_name": "name",
    "legal_name": "name",
    "addr": "address",
    "registered_address": "address",
    "reg_no": "registration_no",
    "registration_number": "registration_no",
    "company_no": "registration_no",
    "company_number": "registration_no",
    "uen": "registration_no",
    "email_address": "email",
    "signatory_designation": "signatory_title",
    "signatory_position": "signatory_title",
    "signer_name": "signatory_name",
}
_SYNONYMS = {**_ROLE_SYNONYMS, **_ATTRIBUTE_SYNONYMS}
# Longest first, so ``registration_number`` wins over shorter overlaps.
_SYNONYM_ORDER = sorted(_SYNONYMS, key=lambda s: (-len(s), s))

_POSITIONAL = re.compile(
    r"^(?:"
    r"(?:party|parties|side|signatory|person|entity|individual|company)_?(?:\d+|[a-d])"
    r"|(?:first|second|third|fourth|1st|2nd|3rd|4th|other)_party"
    r")(?:_|$)"
)
_SNAKE = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$")
_BOOLEAN_PREFIXES = ("is_", "has_", "include_")
_TYPED_SUFFIXES = ("_date", "_amount", "_value")


def lint_names(
    fields: dict[str, FieldSpec], *, library_names: set[str] | None = None
) -> list[Finding]:
    """NAM001 positional (``party1_name``, ``party_2_*``), NAM002 near-duplicates
    within the pack and against ``library_names`` (normalised edit ratio >= 0.85
    after removing underscores; ``client_name`` vs ``customer_name`` flagged by
    a synonym table), NAM003 style, NAM004 boolean prefix, NAM005 attributes.

    Item fields of lists get NAM003 only (subject ``list.attr``). A cross-library
    NAM002 has ``a`` = the pack's name, ``b`` = the library name and
    ``data["library"] = True``; within-pack pairs are sorted (``a`` < ``b``).
    """
    out: list[Finding] = []
    names = sorted(fields)
    for name in names:
        spec = fields[name]
        loc = _location(spec)
        suggestion = suggest_name(name)
        if _POSITIONAL.match(name):
            out.append(
                make(
                    "NAM001",
                    location=loc,
                    subject=name,
                    name=name,
                    suggestion=suggestion or "<role>_name",
                )
            )
        problem = _style_problem(name)
        if problem:
            out.append(
                make("NAM003", location=loc, subject=name, name=name, problem=problem)
            )
        if spec.type is FieldType.BOOLEAN and not name.startswith(_BOOLEAN_PREFIXES):
            out.append(
                make(
                    "NAM004",
                    location=loc,
                    subject=name,
                    name=name,
                    suggestion="is_" + name,
                )
            )
        attr = _party_attribute(name)
        if attr is not None:
            out.append(
                make(
                    "NAM005",
                    location=loc,
                    subject=name,
                    name=name,
                    attr=attr,
                    allowed=", ".join(PARTY_ATTRIBUTES),
                )
            )
        for item_name in sorted(spec.item_fields):
            full = f"{name}.{item_name}"
            problem = _style_problem(item_name)
            if problem:
                out.append(
                    make(
                        "NAM003",
                        location=_location(spec.item_fields[item_name]) or loc,
                        subject=full,
                        name=full,
                        problem=problem,
                    )
                )
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            if near_duplicate(a, b):
                out.append(
                    make(
                        "NAM002",
                        location=_location(fields[a]),
                        subject=a,
                        a=a,
                        b=b,
                    )
                )
    if library_names:
        for a in names:
            for b in sorted(library_names - set(names)):
                if near_duplicate(a, b):
                    out.append(
                        make(
                            "NAM002",
                            location=_location(fields[a]),
                            subject=a,
                            a=a,
                            b=b,
                            library=True,
                        )
                    )
    return out


def suggest_name(name: str) -> str | None:
    """A role-based replacement for a positional name, or None.

    The role cannot be known from a position ("nothing says party 1 is always
    the client"), so the suggestion keeps a ``<role>`` placeholder and maps
    the attribute into the fixed set: ``party1_name`` -> ``<role>_name``,
    ``party_2_reg_no`` -> ``<role>_registration_no``.
    """
    m = _POSITIONAL.match(name)
    if not m:
        return None
    rest = name[m.end() :].strip("_")
    if not rest:
        return "<role>_name"
    return "<role>_" + _ATTRIBUTE_SYNONYMS.get(rest, rest)


def canonical(name: str) -> str:
    """The name with synonyms replaced at word boundaries (``customer_reg_no``
    -> ``client_registration_no``)."""
    padded = "_" + name.lower() + "_"
    for syn in _SYNONYM_ORDER:
        padded = padded.replace("_" + syn + "_", "_" + _SYNONYMS[syn] + "_")
    return padded.strip("_")


def near_duplicate(a: str, b: str) -> bool:
    """True when ``a`` and ``b`` look like one thing under two names.

    Same after synonyms, or underscore-free ratio >= 0.85, unless the
    names differ only in a number (``address_line1``/``address_line2``) or
    in a whole word that is a different word (``bank_account_name`` /
    ``bank_account_number``, ``client_signature_date`` /
    ``consultant_signature_date``).
    """
    if a == b:
        return False
    ca, cb = canonical(a), canonical(b)
    if ca == cb or ca.replace("_", "") == cb.replace("_", ""):
        return True
    ratio = SequenceMatcher(None, ca.replace("_", ""), cb.replace("_", "")).ratio()
    if ratio < NEAR_RATIO:
        return False
    ta, tb = ca.split("_"), cb.split("_")
    sm = SequenceMatcher(None, ta, tb, autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op != "replace":
            continue
        wa, wb = "".join(ta[i1:i2]), "".join(tb[j1:j2])
        if _differs_by_number(wa, wb):
            return False
        if wa.startswith(wb) or wb.startswith(wa):
            continue
        if SequenceMatcher(None, wa, wb).ratio() < WORD_RATIO:
            return False
    return True


def _differs_by_number(a: str, b: str) -> bool:
    return re.sub(r"\d+", "#", a) == re.sub(r"\d+", "#", b) and a != b


def _style_problem(name: str) -> str | None:
    problems = []
    if name != name.lower():
        problems.append("is not lowercase")
    if "__" in name or name.startswith("_") or name.endswith("_"):
        problems.append("has stray underscores")
    elif name == name.lower() and not _SNAKE.match(name):
        problems.append("is not snake_case")
    if len(name) > MAX_NAME_CHARS:
        problems.append(f"is longer than {MAX_NAME_CHARS} characters ({len(name)})")
    return "; ".join(problems) or None


def _party_attribute(name: str) -> str | None:
    """The attribute part of a role-prefixed name when it is outside the fixed
    set (typed facts such as ``client_signature_date`` are not attributes)."""
    for role in sorted(PARTY_ROLES, key=len, reverse=True):
        if name.startswith(role + "_"):
            rest = name[len(role) + 1 :]
            if not rest or rest in PARTY_ATTRIBUTES:
                return None
            if rest.endswith(_TYPED_SUFFIXES):
                return None
            return rest
    return None


def _location(spec: FieldSpec) -> SourceLocation | None:
    return spec.occurrences[0].location if spec.occurrences else None
