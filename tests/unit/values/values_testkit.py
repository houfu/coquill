"""Builders shared by the typed-value tests (WP-A1). A uniquely named module
(not conftest) so it cannot collide with other packages' test helpers."""

from __future__ import annotations

import datetime as dt

from coquill_engine.schema.common import FieldType
from coquill_engine.schema.compiled import FieldSpec

TODAY = dt.date(2026, 11, 30)


def make_spec(ftype: FieldType, **kwargs) -> FieldSpec:
    return FieldSpec(name="f", type=ftype, label="The field", **kwargs)
