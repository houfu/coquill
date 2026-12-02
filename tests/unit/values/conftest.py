"""Fixtures for the typed-value tests (WP-A1)."""

from __future__ import annotations

import pytest

from coquill_engine.schema.common import FieldType
from coquill_engine.schema.compiled import ChoiceSpec

from values_testkit import TODAY, make_spec


@pytest.fixture
def today():
    return TODAY


@pytest.fixture
def choice_spec():
    return make_spec(
        FieldType.CHOICE,
        choices=[
            ChoiceSpec(key="bank_transfer", label="Bank transfer"),
            ChoiceSpec(key="cheque", label="Cheque"),
            ChoiceSpec(key="cash", label="Cash"),
        ],
    )
