"""DESIGN §24 RC2: a skipped optional value equals '' and is not unequal to
it; every other comparison with it is still false."""

from __future__ import annotations

from decimal import Decimal

import pytest

from coquill_engine.values.display import skipped


@pytest.mark.req("ENG-4", "D5")
@pytest.mark.parametrize(
    "other,eq",
    [
        ("", True),
        ("x", False),
        ("No", False),
        (0, False),
        (Decimal("5"), False),
        (None, False),
    ],
)
def test_skipped_against_literals(other, eq):
    s = skipped()
    assert (s == other) is eq and (other == s) is eq
    assert (s != other) is False and (other != s) is False
    if not isinstance(other, str) and other is not None:
        assert (s < other) is False and (s > other) is False
    assert (s < "") is False and (s >= "x") is False


@pytest.mark.req("ENG-4")
def test_skipped_against_another_skipped_and_in_lists():
    s, t = skipped(), skipped()
    assert (s == t) is False and (s != t) is False and (s < t) is False
    assert (s in ["", "a"]) is True
    assert (s in ["a", "b"]) is False
    assert (s in [1, 2]) is False


@pytest.mark.req("ENG-4")
def test_skipped_in_the_sandbox_takes_the_author_s_branch():
    from coquill_engine.expr.environment import make_environment

    env = make_environment()
    src = "{% if notes == '' %}No notes.{% else %}Notes: {{ notes }}{% endif %}"
    assert env.from_string(src).render(notes=skipped()) == "No notes."
    src = "{% if notes != '' %}Notes: {{ notes }}{% endif %}"
    assert env.from_string(src).render(notes=skipped()) == ""
    assert (
        env.from_string("{% if notes == 'x' %}X{% endif %}").render(notes=skipped())
        == ""
    )
