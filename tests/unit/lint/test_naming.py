"""WP-B: AUT-14 naming lint (NAM001-NAM005)."""

from __future__ import annotations

import pytest

from coquill_engine.lint.naming import (
    PARTY_ATTRIBUTES,
    PARTY_ROLES,
    lint_names,
    near_duplicate,
    suggest_name,
)
from coquill_engine.schema.common import FieldType, Severity
from coquill_engine.schema.compiled import FieldSpec

#: The 22 top-level names of the spike 1 consulting agreement (tests/corpus/spike1/pack).
SPIKE1 = {
    "agreement_date": FieldType.DATE,
    "client_name": FieldType.TEXT,
    "client_address": FieldType.TEXT,
    "client_email": FieldType.EMAIL,
    "consultant_name": FieldType.TEXT,
    "consultant_address": FieldType.TEXT,
    "consultant_email": FieldType.EMAIL,
    "services_description": FieldType.TEXT,
    "milestones": FieldType.LIST,
    "compensation_amount": FieldType.MONEY,
    "payment_terms": FieldType.TEXT,
    "include_bank_details": FieldType.BOOLEAN,
    "bank_name": FieldType.TEXT,
    "bank_account_name": FieldType.TEXT,
    "bank_account_number": FieldType.TEXT,
    "bank_swift_code": FieldType.TEXT,
    "include_ip_clause": FieldType.BOOLEAN,
    "governing_law": FieldType.TEXT,
    "arbitration_institution": FieldType.TEXT,
    "client_signature_date": FieldType.DATE,
    "consultant_signature_date": FieldType.DATE,
}


def fields(**types) -> dict[str, FieldSpec]:
    return {n: FieldSpec(name=n, type=t) for n, t in types.items()}


def by_code(findings, code):
    return [f for f in findings if f.code == code]


@pytest.mark.req("AUT-14")
def test_party1_name_is_flagged_with_a_role_suggestion():
    findings = lint_names(
        fields(party1_name=FieldType.TEXT, party_2_address=FieldType.TEXT)
    )
    nam001 = by_code(findings, "NAM001")
    assert [f.subject for f in nam001] == ["party1_name", "party_2_address"]
    assert all(f.severity is Severity.WARNING for f in nam001)
    assert "`<role>_name`" in nam001[0].fix
    # The two parties are different parties, not a near-duplicate pair.
    assert by_code(findings, "NAM002") == []


@pytest.mark.req("AUT-14")
def test_near_duplicate_pair_is_flagged():
    findings = lint_names(
        fields(client_name=FieldType.TEXT, customer_name=FieldType.TEXT)
    )
    (f,) = by_code(findings, "NAM002")
    assert (f.data["a"], f.data["b"]) == ("client_name", "customer_name")
    assert f.severity is Severity.WARNING


@pytest.mark.req("AUT-14")
@pytest.mark.parametrize(
    "a,b",
    [
        ("effective_date", "effective_data"),
        ("clientname", "client_name"),
        ("agreement_date", "agreement_dates"),
        ("discloser_name", "disclosing_party_name"),
        ("client_reg_no", "customer_registration_number"),
        ("supplier_address", "provider_address"),
    ],
)
def test_near_duplicates(a, b):
    assert near_duplicate(a, b)


@pytest.mark.req("AUT-14")
@pytest.mark.parametrize(
    "a,b",
    [
        ("bank_account_name", "bank_account_number"),
        ("client_signature_date", "consultant_signature_date"),
        ("address_line1", "address_line2"),
        ("party1_name", "party2_name"),
        ("start_date", "end_date"),
        ("client_name", "client_email"),
    ],
)
def test_not_near_duplicates(a, b):
    assert not near_duplicate(a, b)


@pytest.mark.req("AUT-14")
def test_spike1_names_are_clean():
    findings = lint_names(fields(**SPIKE1))
    assert findings == []


@pytest.mark.req("AUT-14")
def test_library_pass_flags_names_from_other_packs():
    findings = lint_names(
        fields(client_name=FieldType.TEXT, fee=FieldType.MONEY),
        library_names={"customer_name", "fee", "governing_law"},
    )
    (f,) = by_code(findings, "NAM002")
    assert (f.data["a"], f.data["b"], f.data["library"]) == (
        "client_name",
        "customer_name",
        True,
    )


@pytest.mark.req("AUT-14")
def test_style_boolean_and_attribute_notes():
    findings = lint_names(
        fields(
            ClientName=FieldType.TEXT,
            a_very_long_field_name_that_goes_on=FieldType.TEXT,
            bank__name=FieldType.TEXT,
            bank_details=FieldType.BOOLEAN,
            include_schedule=FieldType.BOOLEAN,
            client_uen=FieldType.TEXT,
            client_registration_no=FieldType.TEXT,
        )
    )
    nam003 = {f.subject: f.message for f in by_code(findings, "NAM003")}
    assert "lowercase" in nam003["ClientName"]
    assert "30 characters" in nam003["a_very_long_field_name_that_goes_on"]
    assert "underscores" in nam003["bank__name"]
    nam004 = by_code(findings, "NAM004")
    assert [f.subject for f in nam004] == ["bank_details"]
    assert "`is_bank_details`" in nam004[0].fix
    nam005 = by_code(findings, "NAM005")
    assert [(f.subject, f.data["attr"]) for f in nam005] == [("client_uen", "uen")]
    assert all(
        f.severity is Severity.NOTE for f in by_code(findings, "NAM003") + nam005
    )


@pytest.mark.req("AUT-14")
def test_item_field_style():
    spec = FieldSpec(name="milestones", type=FieldType.LIST)
    spec.item_fields = {"DueDate": FieldSpec(name="DueDate", type=FieldType.DATE)}
    findings = lint_names({"milestones": spec})
    assert [f.subject for f in findings] == ["milestones.DueDate"]


@pytest.mark.req("AUT-14")
def test_suggest_name():
    assert suggest_name("party1_name") == "<role>_name"
    assert suggest_name("party_2_reg_no") == "<role>_registration_no"
    assert suggest_name("second_party_address") == "<role>_address"
    assert suggest_name("client_name") is None
    assert suggest_name("party_address") is None


@pytest.mark.req("AUT-14")
def test_vocabulary():
    assert {"client", "provider", "discloser", "recipient", "consultant"} <= set(
        PARTY_ROLES
    )
    assert PARTY_ATTRIBUTES[:7] == (
        "name",
        "entity_type",
        "jurisdiction",
        "registration_no",
        "address",
        "signatory_name",
        "signatory_title",
    )
