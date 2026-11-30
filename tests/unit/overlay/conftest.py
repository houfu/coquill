"""Fixtures for WP-B overlay tests."""

from __future__ import annotations

import pytest
from wpb_overlay_fakes import compiled_with, consulting, spec


@pytest.fixture
def make_consulting():
    return consulting


@pytest.fixture
def make_compiled():
    return compiled_with


@pytest.fixture
def make_spec():
    return spec


@pytest.fixture(autouse=True)
def _fixed_now(monkeypatch):
    monkeypatch.setenv("COQUILL_NOW", "2026-12-01T09:00:00+08:00")
