"""expr.evaluate: three-valued truth by Jinja itself (DESIGN §5.3)."""

from __future__ import annotations

import pytest

from coquill_engine.errors import InternalError
from coquill_engine.expr import model
from coquill_engine.expr.evaluate import (
    Truth,
    reachable,
    truth,
    truth_for_item,
    value,
)
from coquill_engine.schema.compiled import ExprRef


def ref(src: str, loop_vars=frozenset()) -> ExprRef:
    return model.ref(model.parse(src, loop_vars=frozenset(loop_vars)))


T, F, U = Truth.TRUE, Truth.FALSE, Truth.UNKNOWN


@pytest.mark.req("ENG-1", "ENG-2")
@pytest.mark.parametrize(
    "src,ctx,answered,expected",
    [
        ("a", {"a": True}, {"a"}, T),
        ("a", {}, set(), U),
        ("not a", {"a": False}, {"a"}, T),
        ("not a", {}, set(), U),
        # Kleene: a false conjunct closes the branch even if the other is unanswered
        ("a and b", {"a": False}, {"a"}, F),
        ("a and b", {"a": True}, {"a"}, U),
        ("a or b", {"a": True}, {"a"}, T),
        ("a or b", {"a": False}, {"a"}, U),
        ("(not t == 'a') and t == 'b'", {"t": "b"}, {"t"}, T),
        ("(not t == 'a') and t == 'b'", {"t": "a"}, {"t"}, F),
        ("t in ['a', 'b']", {"t": "c"}, {"t"}, F),
        ("count == 2", {"count": 2}, {"count"}, T),
    ],
)
def test_truth_three_valued(src, ctx, answered, expected):
    assert truth(ref(src), ctx, answered=answered) is expected


@pytest.mark.req("ENG-1", "D5")
def test_missing_name_in_context_is_a_bug_not_false():
    # answered but absent from the context: StrictUndefined -> InternalError,
    # never a silently closed branch (undefined_to_none=False).
    with pytest.raises(InternalError):
        truth(ref("a"), {}, answered={"a"})
    with pytest.raises(InternalError):
        truth(ref("a == 'x'"), {}, answered={"a"})


@pytest.mark.req("ENG-1")
def test_truth_uses_the_display_wrappers_like_the_renderer():
    from coquill_engine.values.display import wrap

    ctx = {
        "effective_date": wrap("date", "2026-12-05", fmt=None, label="Effective date"),
        "signature_date": wrap("date", "2026-12-01", fmt=None, label="Signature date"),
        "seat": wrap("choice", "siac", fmt=None, label="Seat"),
        "skip": wrap("skipped", None, fmt=None, label="Skip"),
    }
    answered = set(ctx)
    assert truth(ref("effective_date > signature_date"), ctx, answered=answered) is T
    assert truth(ref("seat == 'siac'"), ctx, answered=answered) is T
    assert truth(ref("seat in ['icc', 'lcia']"), ctx, answered=answered) is F
    assert truth(ref("skip"), ctx, answered=answered) is F  # skipped is falsy


@pytest.mark.req("ENG-1")
def test_truth_for_item_rewrites_paths_and_scopes_the_item():
    e = ref("p.is_company and firm", {"p"})
    assert e.names == ["p.is_company", "firm"]
    ctx = {"parties": [{"is_company": False}, {"is_company": True}], "firm": True}
    answered = {"parties[1].is_company", "parties[2].is_company", "firm"}
    kw = dict(answered=answered, list_name="parties", loop_var="p")
    assert truth_for_item(e, ctx, index=1, **kw) is F
    assert truth_for_item(e, ctx, index=2, **kw) is T
    # item 2 attribute unanswered -> unknown
    kw["answered"] = {"parties[1].is_company", "firm"}
    assert truth_for_item(e, ctx, index=2, **kw) is U
    # loop built-ins are available
    first = ref("loop.first", {"p"})
    kw["answered"] = set()
    assert truth_for_item(first, ctx, index=1, **kw) is T
    assert truth_for_item(first, ctx, index=2, **kw) is F


@pytest.mark.req("ENG-1")
def test_value_and_reachable():
    from coquill_engine.schema.common import FieldType
    from coquill_engine.schema.compiled import (
        CompiledTemplate,
        FieldSpec,
        OverlayInfo,
        TemplateInfo,
    )

    assert value(ExprRef("a + b", ["a", "b"]), {"a": 2, "b": 3}) == 5
    compiled = CompiledTemplate(
        schema="s",
        engine_version="v",
        cache_key="k",
        pack="p",
        template=TemplateInfo(file="t.docx", sha256="x", size=0),
        overlay=OverlayInfo(file=None, sha256=None, schema=None, display_name="p"),
        fields={
            "a": FieldSpec(name="a", type=FieldType.BOOLEAN),
            "x": FieldSpec(name="x", type=FieldType.TEXT, when=ref("a")),
            "y": FieldSpec(name="y", type=FieldType.TEXT, when=ref("not a")),
            "z": FieldSpec(name="z", type=FieldType.TEXT, when=ref("b")),
        },
    )
    got = reachable(compiled, {"a": True}, {"a"})
    assert got == {"a": T, "x": T, "y": F, "z": U}
