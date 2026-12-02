"""expr.model: the restricted expression AST, canonical source, algebra."""

from __future__ import annotations

import pytest

from coquill_engine.expr import model
from coquill_engine.expr.model import Expr, UnsupportedExpression

ROUND_TRIP = [
    "seat == 'icc'",
    "seat != 'icc'",
    "a and b and c",
    "a or (b and c)",
    "(a or b) and not c",
    "not (a and b)",
    "x in ['a', 'b']",
    "not x in ['a', 'b']",
    "count >= 2",
    "fee > -1",
    "flag == true",
    "x == none",
    "name|upper",
    "items|length > 0",
    "x|join(', ', last=' and ')",
    "count|plural('item', 'items')",
    "it == 'O\\'Brien \\\\ Co'",
    "rate == 1.5",
    "item.due_date > effective_date",
    "loop.first and item.flag",
]


@pytest.mark.req("ENG-1", "ENG-2")
@pytest.mark.parametrize("src", ROUND_TRIP)
def test_parse_to_source_round_trip(src):
    lv = frozenset({"item"})
    e = model.parse(src, loop_vars=lv)
    canonical = model.to_source(e)
    again = model.parse(canonical, loop_vars=lv)
    assert again == e
    assert model.to_source(again) == canonical


@pytest.mark.req("ENG-1")
def test_canonical_spelling():
    e = model.parse('t=="a" and(b or c)')
    assert model.to_source(e) == "t == 'a' and (b or c)"
    # Jinja's binary, left-nested and/or is flattened
    assert model.parse("a and b and c") == Expr(
        "and", None, (Expr("name", "a"), Expr("name", "b"), Expr("name", "c"))
    )
    # x not in [...] is not (x in [...])
    assert model.to_source(model.parse("x not in ['a']")) == "not x in ['a']"
    # tuple on the right of in becomes a list
    assert model.to_source(model.parse("x in ('a', 'b')")) == "x in ['a', 'b']"


@pytest.mark.req("ENG-1")
def test_arith_round_trip_when_allowed():
    for src in ["fee * 1.09", "(a + b) * c", "a + b + c", "a - (b - c)"]:
        e = model.parse(src, allow_arith=True)
        assert model.parse(model.to_source(e), allow_arith=True) == e


@pytest.mark.req("ENG-1")
def test_names_order_and_loop_excluded():
    e = model.parse(
        "loop.first and item.x == a or b|join(sep)", loop_vars=frozenset({"item"})
    )
    assert model.names(e) == ["item.x", "a", "b", "sep"]
    r = model.ref(e)
    assert r.src == model.to_source(e) and r.names == ["item.x", "a", "b", "sep"]


@pytest.mark.req("ENG-1")
def test_conj_disj_negate():
    a, b, c = (model.parse(x) for x in "abc")
    assert model.conj([]) is None
    assert model.conj([a]) == a
    assert model.to_source(model.conj([a, model.conj([b, c]), a])) == "a and b and c"
    assert model.disj([a, None]) is None
    assert model.disj([]) is None
    assert model.to_source(model.disj([a, model.disj([b, c])])) == "a or b or c"
    assert model.negate(model.negate(a)) == a
    elif_eff = model.conj(
        [model.negate(model.parse("t == 'a'")), model.parse("t == 'b'")]
    )
    assert (
        model.to_source(elif_eff) == "(not t == 'a') and t == 'b'"
    )  # DESIGN §5.1 parentheses


@pytest.mark.req("ENG-1")
def test_describe_plain_words():
    e = model.parse("seat == 'icc' and emergency_arbitrator")
    assert (
        model.describe(
            e, {"seat": "Seat", "emergency_arbitrator": "Emergency arbitrator"}
        )
        == 'Seat is "icc" and Emergency arbitrator is yes'
    )
    assert model.describe(model.parse("not x"), {}) == "X is no"
    assert model.describe(model.parse("t in ['a', 'b']"), {}) == 'T is one of "a", "b"'


REJECTED = [
    # src, code, allow_arith
    ("f(x)", "TPL005", False),
    ("a.b.c(1)", "TPL005", False),
    ("x|round(2)", "TPL006", False),
    ("x|default('n')", "TPL006", False),
    ("a * b", "TPL009", False),
    ("a // b", "TPL015", True),
    ("first ~ last", "TPL015", False),
    ("x if y else z", "TPL015", False),
    ("d['k']", "TPL015", False),
    ("{'a': 1}", "TPL015", False),
    ("a < b < c", "TPL015", False),
    ("x in other_field", "TPL015", False),
    ("client.name", "TPL016", False),
    ("loop.index", "TPL017", False),
    ("x.__class__", "TPL018", False),
    ("cycler.__init__.__globals__.os.getcwd()", "TPL018", False),
    ("x is defined", "TPL020", False),
    ("x ==", "TPL001", False),
]


@pytest.mark.req("ENG-1", "ENG-2", "ENG-3")
@pytest.mark.parametrize("src,code,arith", REJECTED)
def test_unsupported_constructs_carry_a_code(src, code, arith):
    with pytest.raises(UnsupportedExpression) as info:
        model.parse(src, allow_arith=arith)
    assert info.value.code == code


@pytest.mark.req("ENG-1")
def test_loop_var_rename():
    e = model.parse("p.is_company and x", loop_vars=frozenset({"p"}))
    assert model.to_source(model.rename_loop_var(e, "p", "party")) == (
        "party.is_company and x"
    )
