import sys; sys.path.insert(0, "repo/scripts"); import analyze, jinja2, json
from jinja2 import meta
env = jinja2.Environment()
P = {"01_elif": "{% if t == 'a' %}A {{ x_a }}{% elif t == 'b' %}B {{ x_b }}{% else %}C {{ x_c }}{% endif %}",
     "07_filters": "{{ name|upper }} {{ amount | round(2) }} {{ note | default('none') }} {{ party_name }}",
     "08_expressions": "{{ price * qty }} {{ first ~ ' ' ~ last }}",
     "09_loop_index": "{% for i in items %}{{ loop.index }}. {{ i.text }}{% endfor %}",
     "05_and_or": "{% if a and b %}{{ both }}{% endif %}",
     "12_set_macro": "{% set full = first ~ last %}{{ full }}",
     "17_comment": "{# {{ hidden }} #}{{ shown }}",
     "18_func_call": "{{ country_name(gov_law) }}"}
for k, src in P.items():
    unc, conds, loops, bools = analyze.analyze_template(src)
    m, _ = analyze.build_manifest(".", "t.md", "markdown", unc, conds, loops, bools, "/nonexistent")
    ctx = {v["name"]: (True if v["type"] == "boolean" else "V_" + v["name"]) for v in m["variables"]}
    for c in m["conditionals"]:
        for v in c["if_variables"] + c["else_variables"]: ctx[v["name"]] = "V_" + v["name"]
    for l in m["loops"]: ctx[l["collection"]] = [{v["name"]: "I_" + v["name"] for v in l["variables"]}]
    oracle = sorted(meta.find_undeclared_variables(env.parse(src)))
    try: out = jinja2.Template(src).render(**ctx)
    except Exception as e: out = f"ERROR {type(e).__name__}: {e}"
    print(f"{k}: jinja2.meta={oracle} | manifest-collects={sorted(ctx)} | render={out!r}")
