"""Fixtures for the WP-L command tests; helpers live in ``l_helpers``."""

from __future__ import annotations

import pytest

from l_helpers import NOW, Project


@pytest.fixture(autouse=True)
def _now(monkeypatch):
    monkeypatch.setenv("COQUILL_NOW", NOW)
    monkeypatch.delenv("COQUILL_PROJECT", raising=False)


@pytest.fixture
def project(tmp_path) -> Project:
    return Project(tmp_path / "project")
