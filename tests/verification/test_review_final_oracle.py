"""Third review (DESIGN section 23), RB1 to RB11, through the real CLI.

Each case pins a rule on its wrong side and has a twin on the accept side.
Documents are built in code; outputs are read back with zipfile and
ElementTree. The line-order test (RB1g) is generated: it shuffles every
answers file the repository ships and requires the same document each time.
"""

from __future__ import annotations

import json
import random
import re
import shutil
from pathlib import Path

import pytest

from oracle_author import (
    Cli,
    V_,
    _order,
    decide_all,
    intake,
    is_ready,
    run_stages,
    stage,
)
from oracle_cli import REPO, jobfile, make_docx, run, set_, start
from test_review_oracle import DRAFT, doc_paras, fill, outs, project

import yaml

NOTE_BODY = [
    "Parties:",
    "{%p for m in ms %}",
    "{{ m.name }}{% if m.has_note %} (note: {{ m.note }}){% endif %}",
    "{%p endfor %}",
    "End.",
]
NOTE_OV = DRAFT + "fields:\n  ms:\n    fields:\n      note: {required: false}\n"


def lint(root) -> tuple[int, str]:
    rc, out, err = run(root, ["lint", "p"])
    return rc, out + err


def final_paras(root) -> list[str]:
    docs = [d for d in outs(root) if "_DRAFT" not in d.name]
    assert docs, "no document was written"
    return doc_paras(docs[0])


# ----------------------------------------------------------------------- RB1

ITEMS_DEP_FIRST = (
    "ms:\n  - name: Alpha\n    note: Note for Alpha\n    has_note: yes\n"
    "  - name: Beta\n    has_note: yes\n"
)
ITEMS_GATE_FIRST = (
    "ms:\n  - name: Alpha\n    has_note: yes\n    note: Note for Alpha\n"
    "  - name: Beta\n    has_note: yes\n"
)


def _check_two_items(paras: list[str]):
    assert "Alpha (note: Note for Alpha)" in paras, paras
    beta = next(p for p in paras if p.startswith("Beta"))
    assert "Note for Alpha" not in beta, beta


@pytest.mark.xfail(
    strict=True,
    reason="RB1: a deferred list[-1] line rebinds to the last item, so notes land on the wrong item",
)
@pytest.mark.req("ENG-5", "GEN-8")
def test_rb1_fill_keeps_each_items_note_with_its_item(tmp_path):
    """RB1 `fill` with each item's note line before its has_note line prints Alpha's note on Alpha and none on Beta."""
    root = project(tmp_path, "rb1", NOTE_BODY, NOTE_OV)
    rc, out, err = fill(root, ITEMS_DEP_FIRST)
    assert rc == 0, out[:400]
    _check_two_items(final_paras(root))


@pytest.mark.req("ENG-5", "GEN-8")
def test_rb1_twin_gate_first_order_within_each_item(tmp_path):
    """RB1 twin: gate-first order within each item prints the same."""
    root = project(tmp_path, "rb1t", NOTE_BODY, NOTE_OV)
    rc, out, err = fill(root, ITEMS_GATE_FIRST)
    assert rc == 0, out[:400]
    _check_two_items(final_paras(root))


def _set_items(tmp_path, name, gate_first: bool):
    root = project(tmp_path, name, NOTE_BODY, NOTE_OV)
    job, rc, out = start(root, "p", "!end\n")
    gate = "!quote ms[-1].has_note: yes\nms[-1].has_note: yes\n"
    first = "ms[+].name: Alpha\n"
    first += (
        gate + "ms[-1].note: Note for Alpha\n"
        if gate_first
        else ("ms[-1].note: Note for Alpha\n" + gate)
    )
    body = f"!turn 2\n{first}ms[+].name: Beta\n{gate}!end\n"
    rc, out = set_(root, job, body)
    assert "rejected" not in out, out[:600]
    rc, out, _ = run(root, ["finish", job, "--no-pdf"])
    assert rc == 0, out[:500]
    return final_paras(root)


@pytest.mark.xfail(strict=True, reason="RB1: the same rebinding through one set body")
@pytest.mark.req("ENG-5", "GEN-5")
def test_rb1_set_body_with_the_note_before_the_gate_keeps_items_apart(tmp_path):
    """RB1 one `set` body with each item's note line before its has_note line keeps each note on its own item."""
    _check_two_items(_set_items(tmp_path, "rb1s", gate_first=False))


@pytest.mark.req("ENG-5", "GEN-5")
def test_rb1_twin_set_body_gate_first(tmp_path):
    """RB1 twin: the same `set` body with the gate first."""
    _check_two_items(_set_items(tmp_path, "rb1sg", gate_first=True))


# ---------------------------------------------------------------------- RB1g

SHUFFLES = 5


def _shuffled(node, rng):
    if isinstance(node, dict):
        keys = list(node)
        rng.shuffle(keys)
        return {k: _shuffled(node[k], rng) for k in keys}
    if isinstance(node, list):
        return [_shuffled(v, rng) for v in node]
    return node


def _write(path: Path, data, as_json: bool):
    if as_json:
        path.write_text(
            json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    else:
        path.write_text(
            yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8"
        )


def _load(path: Path):
    text = path.read_text("utf-8")
    if path.suffix == ".json":
        return json.loads(text)
    return yaml.load(text, Loader=yaml.BaseLoader)  # every scalar stays a string


def _render_text(tmp_path: Path, tag: str, pack: str | None, answers: Path, body=None):
    root = tmp_path / tag
    if pack:
        shutil.copytree(REPO / "examples" / pack, root / "templates" / pack)
        (root / "output").mkdir(parents=True)
        name = pack
    else:
        root = project(tmp_path, tag, NOTE_BODY, NOTE_OV)
        name = "p"
    rc, out, err = run(root, ["fill", name, "--answers", str(answers), "--no-pdf"])
    if rc != 0:
        return None
    docs = outs(root)
    return "\n".join(doc_paras(docs[0])) if docs else None


def _answer_files():
    found = []
    for pack_dir in sorted((REPO / "examples").iterdir()):
        for f in sorted((pack_dir / "tests").glob("*.answers.*")):
            found.append((pack_dir.name, f))
    return found


@pytest.mark.req("ENG-5", "GEN-8")
@pytest.mark.parametrize(
    "pack,answers",
    _answer_files(),
    ids=[f"{p}/{f.name}" for p, f in _answer_files()],
)
def test_rb1g_shuffled_answers_render_the_same_document(tmp_path, pack, answers):
    """RB1g Every shipped answers file, shuffled under five seeds (item key order included), renders the same text as the unshuffled file."""
    base = _render_text(tmp_path, "base", pack, answers)
    if base is None:
        pytest.skip("fill does not accept this answers file today")
    data = _load(answers)
    for seed in range(SHUFFLES):
        f = tmp_path / f"shuffled_{seed}{answers.suffix}"
        _write(f, _shuffled(data, random.Random(seed)), answers.suffix == ".json")
        text = _render_text(tmp_path, f"s{seed}", pack, f)
        assert text == base, f"{answers.name}: seed {seed} changed the document"


@pytest.mark.xfail(
    strict=True,
    reason="RB1g: the two-item list renders differently when an item's note line precedes its gate",
)
@pytest.mark.req("ENG-5", "GEN-8")
def test_rb1g_a_two_item_list_with_different_values_survives_every_order(tmp_path):
    """RB1g The two-item list with a different note per item renders the same text under five seeds."""
    data = {
        "ms": [
            {"name": "Alpha", "note": "Note for Alpha", "has_note": "yes"},
            {"name": "Beta", "note": "Note for Beta", "has_note": "yes"},
        ]
    }
    f = tmp_path / "base.yaml"
    _write(f, data, False)
    base = _render_text(tmp_path, "base", None, f)
    assert base and "Alpha (note: Note for Alpha)" in base
    assert "Beta (note: Note for Beta)" in base
    for seed in range(SHUFFLES):
        g = tmp_path / f"sh_{seed}.yaml"
        _write(g, _shuffled(data, random.Random(seed)), False)
        assert _render_text(tmp_path, f"s{seed}", None, g) == base, f"seed {seed}"


# ----------------------------------------------------------------------- RB2

SUM_BODY = ["A {{ alpha }} B {{ beta }}; total {{ total }}."]


@pytest.mark.xfail(
    strict=True, reason="RB2: untyped operands of + join as text; lint is clean"
)
@pytest.mark.req("ENG-3", "ENG-4")
def test_rb2_a_sum_of_untyped_fields_is_ovl017(tmp_path):
    """RB2 `total: "alpha + beta"` with no types declared: lint reports OVL017 (not a silent text join)."""
    root = project(
        tmp_path, "rb2", SUM_BODY, DRAFT + 'computed:\n  total: "alpha + beta"\n'
    )
    rc, out = lint(root)
    assert "OVL017" in out, out[:500]


@pytest.mark.xfail(
    strict=True, reason="RB2: untyped operands under * lint clean and crash at render"
)
@pytest.mark.req("ENG-3", "ENG-4")
def test_rb2_a_nested_sum_under_a_product_is_a_lint_error_not_a_crash(tmp_path):
    """RB2 `(base_fee + disbursements) * 1.09` with no types: a lint error, not a render crash."""
    body = ["Fee {{ base_fee }} and {{ disbursements }}; total {{ total }}."]
    ov = DRAFT + 'computed:\n  total: "(base_fee + disbursements) * 1.09"\n'
    root = project(tmp_path, "rb2n", body, ov)
    rc, out = lint(root)
    assert "OVL017" in out or "error" in out.lower().replace("0 errors", ""), out[:500]
    assert "E_INTERNAL" not in out


@pytest.mark.req("ENG-3", "ENG-4")
def test_rb2_twin_typed_operands_sum(tmp_path):
    """RB2 twin: alpha and beta typed number sum to 150."""
    ov = (
        DRAFT
        + "fields:\n  alpha: {type: number}\n  beta: {type: number}\n"
        + 'computed:\n  total: "alpha + beta"\n'
    )
    root = project(tmp_path, "rb2t", SUM_BODY, ov)
    rc, out = lint(root)
    assert "OVL017" not in out
    rc, out, err = fill(root, "alpha: 100\nbeta: 50\n")
    assert rc == 0, out[:400]
    text = "\n".join(final_paras(root))
    assert "150" in text and "10050" not in text


@pytest.mark.req("ENG-3", "ENG-4")
def test_rb2_twin_a_quoted_string_joins_text(tmp_path):
    """RB2 twin: `full: "first + ' ' + last"` joins text and lints clean."""
    ov = DRAFT + "computed:\n  full: \"first + ' ' + last\"\n"
    body = ["{{ first }} {{ last }}", "Dear {{ full }}."]
    root = project(tmp_path, "rb2j", body, ov)
    rc, out = lint(root)
    assert "OVL017" not in out and "error:" not in out, out[:400]
    rc, out, err = fill(root, "first: Priya\nlast: Raman\n")
    assert rc == 0, out[:400]
    assert "Dear Priya Raman." in final_paras(root)


# ----------------------------------------------------------------------- RB3


def _filter_body(cond: str, names: str) -> list[str]:
    return [f"Vals: {names}", f"{{%p if {cond} %}}", "HIT.", "{%p endif %}", "End."]


@pytest.mark.xfail(
    strict=True, reason="RB3: date, iso and ordinal results are not classed as text"
)
@pytest.mark.req("ENG-4", "ENG-10")
@pytest.mark.parametrize(
    "name,cond,names",
    [
        ("date", "signing_date|date('yyyy') == 2026", "{{ signing_date }}"),
        ("iso", "signing_date|iso == 2026", "{{ signing_date }}"),
        ("ordinal", "qty|ordinal == 3", "{{ qty }}"),
    ],
)
def test_rb3_a_text_filter_result_against_a_number_is_tpl027(
    tmp_path, name, cond, names
):
    """RB3 `signing_date|date('yyyy') == 2026`, `|iso == 2026`, `qty|ordinal == 3`: lint TPL027."""
    root = project(tmp_path, f"rb3{name}", _filter_body(cond, names))
    rc, out = lint(root)
    assert "TPL027" in out, out[:500]


@pytest.mark.req("ENG-4", "ENG-10")
def test_rb3_twin_a_text_filter_result_against_a_string_hits(tmp_path):
    """RB3 twin: `signing_date|date('yyyy') == '2026'` prints HIT."""
    root = project(
        tmp_path,
        "rb3t",
        _filter_body("signing_date|date('yyyy') == '2026'", "{{ signing_date }}"),
    )
    rc, out, err = fill(root, "signing_date: 2026-03-01\n")
    assert rc == 0, out[:400]
    assert "HIT." in final_paras(root)


def _registry():
    from coquill_engine.values.filters import FILTERS

    return sorted(FILTERS)


#: the call and the field the call needs (all but `length` return text)
FILTER_CASES = {
    "date": ("signing_date|date('yyyy')", "signing_date"),
    "iso": ("signing_date|iso", "signing_date"),
    "money": ("fee_amount|money('plain')", "fee_amount"),
    "in_words": ("qty|in_words", "qty"),
    "ordinal": ("qty|ordinal", "qty"),
    "plural": ("qty|plural('day', 'days')", "qty"),
    "join": ("names|join(', ')", "names"),
    "slug": ("name|slug", "name"),
    "upper": ("name|upper", "name"),
    "lower": ("name|lower", "name"),
    "title": ("name|title", "name"),
    "capitalize": ("name|capitalize", "name"),
    "trim": ("name|trim", "name"),
}


def test_rb3_the_walk_covers_every_registered_filter():
    """RB3 the walk below names every filter in the registry (a new filter must be added to it)."""
    assert set(_registry()) - {"length"} == set(FILTER_CASES)


@pytest.mark.req("ENG-4", "ENG-10")
@pytest.mark.parametrize(
    "fname",
    [
        (
            pytest.param(
                f,
                marks=pytest.mark.xfail(
                    strict=True, reason="RB3: the filter's result class is not text"
                ),
            )
            if f
            in ["date", "in_words", "iso", "join", "money", "ordinal", "plural", "slug"]
            else f
        )
        for f in sorted(FILTER_CASES)
    ],
)
def test_rb3_every_text_filter_against_a_number_literal_is_tpl027(tmp_path, fname):
    """RB3 For each filter whose result is text, `x|f == 5` is TPL027."""
    call, field = FILTER_CASES[fname]
    root = project(
        tmp_path, f"rb3w_{fname}", _filter_body(f"{call} == 5", f"{{{{ {field} }}}}")
    )
    rc, out = lint(root)
    assert "TPL027" in out, f"{fname}: lint is clean: {out[:300]}"


@pytest.mark.req("ENG-4", "ENG-10")
def test_rb3_twin_length_is_a_number_and_compares_with_one(tmp_path):
    """RB3 twin: `name|length == 5` (a number) is not TPL027."""
    root = project(tmp_path, "rb3len", _filter_body("name|length == 5", "{{ name }}"))
    rc, out = lint(root)
    assert "TPL027" not in out


# ----------------------------------------------------------------------- RB4


def _freeze_with_help(tmp_path, name, b1, b2, help_text):
    d = Path(tmp_path) / name
    d.mkdir(parents=True)
    d1 = make_docx(d / "a.docx", _order(b1, False))
    d2 = make_docx(d / "b.docx", _order(b2, False))
    root, cli = intake(
        d,
        "ws",
        [d1, d2],
        pack="ord",
        origin="executed orders, fictitious",
        basis="engagement_terms",
        scope="private",
    )
    tbl = json.loads((root / "authoring/ord/proposal.json").read_text("utf-8"))
    special = {r["id"]: V_("buyer_name") for r in tbl["rows"] if r.get("quote") == b1}
    assert decide_all(root, cli, "ord", special, "reject")[0] == 0
    assert stage(cli, "ord", "tag")[0] == 0
    ov = (
        "turn: 5\noverlay:\n  coquill: 3\n  meta: {display_name: Order, category: legal}\n"
        f"  fields:\n    buyer_name: {{label: Buyer, help: {json.dumps(help_text)}}}\n"
        "by: Vera Verifier\n!end\n"
    )
    ans = f"turn: 6\nsrc1:\n  buyer_name: {b1}\nsrc2:\n  buyer_name: {b2}\n!end\n"
    done = run_stages(cli, "ord", ov, ans)
    return root, done


@pytest.mark.xfail(
    strict=True,
    reason="RB4: a one-word source value is never searched as a whole value in help",
)
@pytest.mark.req("AUT-9", "ENG-18")
@pytest.mark.parametrize(
    "help_text",
    ["Short trading name, e.g. adidas", "Adidas is the usual buyer"],
    ids=["lower-case", "sentence-opening"],
)
def test_rb4_a_one_word_source_value_in_help_blocks_freeze(tmp_path, help_text):
    """RB4 Buyer `adidas` in the sources: help holding it (also capitalised at a sentence start) is refused at freeze (exit 13)."""
    root, done = _freeze_with_help(tmp_path, "rb4", "adidas", "birkenstock", help_text)
    assert done["prove"][0] == 0, done["prove"][1][:400]
    assert done["freeze"][0] == 13, done["freeze"][1][:400]
    assert not is_ready(root, "ord")


@pytest.mark.req("AUT-9", "ENG-18")
def test_rb4_twin_plain_help_freezes_ready(tmp_path):
    """RB4 twin: help `Short trading name of the buyer` freezes ready."""
    root, done = _freeze_with_help(
        tmp_path, "rb4t", "adidas", "birkenstock", "Short trading name of the buyer"
    )
    assert done.get("freeze", (1, ""))[0] == 0, done
    assert is_ready(root, "ord")


@pytest.mark.req("AUT-9", "ENG-18")
def test_rb4_twin_a_value_that_is_also_fixed_template_text_does_not_block(tmp_path):
    """RB4 twin: a one-word value ("Singapore") that also occurs in the template's own fixed text does not block."""
    root, done = _freeze_with_help(
        tmp_path, "rb4f", "Singapore", "Perth", "Name of the buyer, e.g. Singapore"
    )
    assert done.get("freeze", (1, ""))[0] == 0, {k: v[1][:300] for k, v in done.items()}
    assert is_ready(root, "ord")


# ----------------------------------------------------------------------- RB5

JSON_BODY = ["Client {{ client }}. Fee {{ fee }}."]


@pytest.mark.xfail(
    strict=True, reason="RB5: JSON answers are read without a duplicate-key check"
)
@pytest.mark.req("ENG-5", "GEN-8")
def test_rb5_a_repeated_key_in_a_json_answers_file_is_refused(tmp_path):
    """RB5 `fill --answers a.json` with a repeated "client" key is refused (exit 5)."""
    root = project(tmp_path, "rb5", JSON_BODY)
    f = root / "a.json"
    f.write_text('{"client": "Acme Pte Ltd", "fee": "100", "client": "Beta LLP"}')
    rc, out, err = run(root, ["fill", "p", "--answers", str(f), "--no-pdf"])
    assert rc == 5, (rc, out[:300])
    assert not outs(root)


@pytest.mark.req("ENG-5", "GEN-8")
def test_rb5_twin_the_same_json_without_the_repeat_fills(tmp_path):
    """RB5 twin: the same JSON without the repeat fills."""
    root = project(tmp_path, "rb5t", JSON_BODY)
    f = root / "a.json"
    f.write_text('{"client": "Acme Pte Ltd", "fee": "100"}')
    rc, out, err = run(root, ["fill", "p", "--answers", str(f), "--no-pdf"])
    assert rc == 0, out[:300]
    assert "Client Acme Pte Ltd. Fee 100." in final_paras(root)


# ----------------------------------------------------------------------- RB6

PLAN_OV = (
    DRAFT
    + "fields:\n  plan:\n    choices:\n      gold: {label: Gold}\n      silver: {label: Silver}\n"
    + "  previous_plan:\n    choices:\n      gold: {label: Gold}\n      silver: {label: Silver}\n"
)


def _plan_body(literal: str) -> list[str]:
    return [
        "Plan {{ plan }} was {{ previous_plan }}",
        "{%p if plan == previous_plan %}",
        "Unchanged.",
        "{%p endif %}",
        f"{{%p if plan == '{literal}' %}}",
        "Gold perks apply.",
        "{%p endif %}",
    ]


@pytest.mark.xfail(
    strict=True,
    reason="RB6: TPL013 is skipped when the field is also compared with another field",
)
@pytest.mark.req("ENG-4", "AUT-6")
def test_rb6_a_misspelt_literal_against_declared_choices_is_tpl013(tmp_path):
    """RB6 With gold/silver declared for plan and previous_plan, `plan == 'glod'` is TPL013 even beside a field-to-field comparison."""
    root = project(tmp_path, "rb6", _plan_body("glod"), PLAN_OV)
    rc, out = lint(root)
    assert "TPL013" in out, out[:500]


@pytest.mark.req("ENG-4", "AUT-6")
def test_rb6_twin_the_right_spelling_lints_clean_and_prints(tmp_path):
    """RB6 twin: spelt 'gold', lint has no error and the clause prints."""
    root = project(tmp_path, "rb6t", _plan_body("gold"), PLAN_OV)
    rc, out = lint(root)
    assert "TPL013" not in out
    rc, out, err = fill(root, "plan: gold\nprevious_plan: silver\n")
    assert rc == 0, out[:400]
    assert "Gold perks apply." in final_paras(root)


# ----------------------------------------------------------------------- RB7


@pytest.mark.xfail(
    strict=True,
    reason="RB7: lint raises StopIteration (E_INTERNAL) on a three-way clash",
)
@pytest.mark.req("ENG-4")
def test_rb7_a_three_way_type_clash_is_reported_not_raised(tmp_path):
    """RB7 `count: number`, `qty > 5`, `qty == fee_amount`, `qty == count`: lint reports TPL027 and does not fail with E_INTERNAL."""
    body = [
        "{{ qty }} {{ fee_amount }} {{ count }}",
        "{%p if qty > 5 %}",
        "Big.",
        "{%p endif %}",
        "{%p if qty == fee_amount %}",
        "Same.",
        "{%p endif %}",
        "{%p if qty == count %}",
        "Same2.",
        "{%p endif %}",
    ]
    root = project(tmp_path, "rb7", body, DRAFT + "fields:\n  count: {type: number}\n")
    rc, out = lint(root)
    assert "E_INTERNAL" not in out, out[:400]
    assert "TPL027" in out, out[:400]


# ----------------------------------------------------------------------- RB8

NOTES_BODY = ["Order.{% if notes != '' %} Notes: {{ notes }}{% endif %}"]
NOTES_OV = DRAFT + "fields:\n  notes: {required: false}\n"


@pytest.mark.xfail(
    strict=True,
    reason="RB8: `!= ''` makes the field a choice and the answer is rejected",
)
@pytest.mark.req("ENG-3", "ENG-4")
def test_rb8_an_answer_is_accepted_when_the_template_tests_against_empty(tmp_path):
    """RB8 `{% if notes != '' %}`: `notes` is not a choice; the answer "Deliver by hand" is accepted and prints."""
    root = project(tmp_path, "rb8", NOTES_BODY, NOTES_OV)
    rc, out, err = fill(root, "notes: Deliver by hand\n")
    assert rc == 0 and "rejected" not in out, out[:500]
    assert "Order. Notes: Deliver by hand" in final_paras(root)


@pytest.mark.req("ENG-3", "ENG-4")
def test_rb8_a_skipped_note_prints_nothing(tmp_path):
    """RB8 a skipped `notes` prints nothing."""
    root = project(tmp_path, "rb8s", NOTES_BODY, NOTES_OV)
    rc, out, err = fill(root, "")
    assert rc == 0, out[:500]
    assert final_paras(root)[0].strip() == "Order."


# ---------------------------------------------------------------------- RB10

GATE_BODY = [
    "Fee {{ fee }} qty {{ qty }}.",
    "{%p if total > 100 %}",
    "Large order approved by {{ approver }}.",
    "{%p endif %}",
    "End.",
]
GATE_OV = (
    DRAFT
    + "fields:\n  fee: {type: number}\n  qty: {type: number}\n"
    + 'computed:\n  total: "fee * qty"\n'
)


@pytest.mark.xfail(
    strict=True,
    reason="RB10: inputs to a computed gate are not gates, so no quote is required",
)
@pytest.mark.req("ENG-3", "GEN-15")
def test_rb10_an_input_to_a_computed_gate_needs_quoted_words(tmp_path):
    """RB10 `fee: 50` sent without `!quote` is rejected like a directly tested field; with quotes it is accepted."""
    root = project(tmp_path, "rb10", GATE_BODY, GATE_OV)
    job, rc, out = start(root, "p", "!end\n")
    rc, out = set_(root, job, "!turn 2\nfee: 50\n!end\n")
    assert re.search(r"rejected: .*fee", out), out[:500]
    rc, out = set_(root, job, "!turn 3\n!quote fee: fifty\nfee: 50\n!end\n")
    assert "rejected" not in out, out[:500]
    assert jobfile(root, job)["scalars"].get("fee"), "fee was not stored"


@pytest.mark.xfail(
    strict=True,
    reason="RB10: a pending input fails the render (exit 11) instead of a pending_gate gap",
)
@pytest.mark.req("ENG-3", "GEN-15")
def test_rb10_a_pending_input_to_a_computed_gate_is_a_gap_not_a_render_failure(
    tmp_path,
):
    """RB10 A draft `finish` with `qty` pending exits 3 with a gap, not 11."""
    root = project(tmp_path, "rb10d", GATE_BODY, GATE_OV)
    job, rc, out = start(
        root, "p", "!turn 1\n!quote fee: fifty\nfee: 50\n!pending qty: later\n!end\n"
    )
    assert job, out
    rc, out, _ = run(root, ["finish", job, "--draft", "--no-pdf"])
    assert rc == 3, (rc, out[:500])
    assert "gaps:" in out or "gap" in out.lower(), out[:500]


# ---------------------------------------------------------------------- RB11


@pytest.mark.xfail(
    strict=True, reason="RB11: the retried [+] line is rejected against max_items"
)
@pytest.mark.req("ENG-5", "GEN-5")
def test_rb11_a_retried_item_line_is_not_counted_against_max_items(tmp_path):
    """RB11 `max_items: 1`, body `ms[+].note`, quoted `ms[-1].has_note`, `ms[-1].name`: one item with all three values, nothing rejected."""
    root = project(
        tmp_path, "rb11", NOTE_BODY, DRAFT + "fields:\n  ms: {max_items: 1}\n"
    )
    body = (
        "!turn 1\nms[+].note: N1\n!quote ms[-1].has_note: yes\n"
        "ms[-1].has_note: yes\nms[-1].name: Alpha\n!end\n"
    )
    job, rc, out = start(root, "p", body)
    assert job, out
    assert "rejected" not in out, out[:600]
    items = jobfile(root, job)["lists"]["ms"]
    assert len(items) == 1, items
    assert {"name", "note", "has_note"} <= set(items[0]["fields"]), items[0][
        "fields"
    ].keys()


# ----------------------------------------------------------------------- RB9


@pytest.mark.xfail(
    strict=False,
    reason="RB9 residual: a computed value over a field behind a condition draws OVL018",
)
@pytest.mark.req("ENG-3", "ENG-4")
def test_rb9_a_computed_value_over_a_conditional_field_warns_ovl018(tmp_path):
    """RB9 `total: "fee + extra"` with `extra` only inside `{% if has_extra %}`: lint warns OVL018."""
    body = [
        "Fee {{ fee }}.",
        "{%p if has_extra %}",
        "Extra {{ extra }}.",
        "{%p endif %}",
        "Total {{ total }}.",
    ]
    ov = (
        DRAFT
        + "fields:\n  fee: {type: number}\n  extra: {type: number}\n"
        + 'computed:\n  total: "fee + extra"\n'
    )
    root = project(tmp_path, "rb9", body, ov)
    rc, out = lint(root)
    assert "OVL018" in out, out[:500]


@pytest.mark.xfail(
    strict=True, reason="RB6: TPL014 reports a tested declared choice as untested"
)
@pytest.mark.req("ENG-4", "AUT-6")
def test_rb6_a_tested_choice_is_not_reported_untested(tmp_path):
    """RB6 spelt 'gold', lint has no TPL014 "untested" for gold (the literal counts as tested)."""
    root = project(tmp_path, "rb6u", _plan_body("gold"), PLAN_OV)
    rc, out = lint(root)
    assert not [l for l in out.splitlines() if "TPL014" in l and "'gold'" in l], out[
        :600
    ]
