import sys, json, yaml
sys.path.insert(0, sys.argv[1])
import analyze
import jinja2

P = {
 "01_elif": ("{% if t == 'a' %}A {{ x_a }}{% elif t == 'b' %}B {{ x_b }}{% else %}C {{ x_c }}{% endif %}", {"t":"b","x_a":"1","x_b":"2","x_c":"3"}),
 "02_if_in_for": ("{% for p in parties %}{{ p.name }}{% if p.is_company %} reg {{ p.reg_no }}{% endif %}{% endfor %}", {"parties":[{"name":"A","is_company":True,"reg_no":"123"}]}),
 "03_for_in_if": ("{% if has_parties %}{% for p in parties %}{{ p.name }}{% endfor %}{% endif %} end {{ tail }}", {"has_parties":True,"parties":[{"name":"A"}],"tail":"T"}),
 "04_if_in_if": ("{% if a %}{% if b %}{{ inner }}{% endif %}{{ outer }}{% endif %}{{ top }}", {"a":True,"b":True,"inner":"I","outer":"O","top":"T"}),
 "05_and_or": ("{% if a and b %}{{ both }}{% endif %}{% if c or d %}{{ either }}{% endif %}{% if not e %}{{ note }}{% endif %}", {"a":1,"b":1,"both":"B","c":0,"d":1,"either":"E","e":0,"note":"N"}),
 "06_neq_in": ("{% if t != 'x' %}{{ v1 }}{% endif %}{% if t in ['a','b'] %}{{ v2 }}{% endif %}", {"t":"a","v1":"1","v2":"2"}),
 "07_filters": ("{{ name|upper }} {{ amount | round(2) }} {{ note | default('none') }} {{ party_name }}", {"name":"x","amount":1.234,"party_name":"P"}),
 "08_expressions": ("{{ price * qty }} {{ first ~ ' ' ~ last }} {{ items|length }} {{ d['k'] }}", {"price":2,"qty":3,"first":"A","last":"B","items":[1],"d":{"k":"v"}}),
 "09_loop_index": ("{% for i in items %}{{ loop.index }}. {{ i.text }}{% endfor %}", {"items":[{"text":"a"},{"text":"b"}]}),
 "10_smart_quotes": ("{% if jurisdiction == “siac” %}{{ seat }}{% endif %}", {"jurisdiction":"siac","seat":"SG"}),
 "11_ws_control": ("{%- if a -%}{{ x_val }}{%- endif -%}", {"a":True,"x_val":"X"}),
 "12_set_macro": ("{% set full = first ~ last %}{{ full }}{% macro m(v) %}{{ v }}{% endmacro %}{{ m(z) }}", {"first":"A","last":"B","z":"Z"}),
 "13_for_tuple": ("{% for k, v in pairs.items() %}{{ k }}={{ v }}{% endfor %}", {"pairs":{"a":1}}),
 "14_for_else": ("{% for i in items %}{{ i.n }}{% else %}{{ empty_msg }}{% endfor %}", {"items":[],"empty_msg":"none"}),
 "15_dq_nospace": ('{% if t=="a" %}{{ v }}{% endif %}', {"t":"a","v":"1"}),
 "16_attr_dotted_toplevel": ("{{ client.name }} {{ client.address }}", {"client":{"name":"C","address":"Ad"}}),
 "17_comment": ("{# {{ hidden }} #}{{ shown }}", {"shown":"S"}),
 "18_func_call": ("{{ country_name(gov_law) }}", {"gov_law":"SG"}),
 "19_unclosed_if": ("{% if a %}{{ x_val }}", {"a":1,"x_val":"X"}),
 "20_if_eq_number": ("{% if count == 2 %}{{ v }}{% endif %}{% if flag == true %}{{ w }}{% endif %}", {"count":2,"v":"V","flag":True,"w":"W"}),
}
out = {}
for k,(src,ctx) in P.items():
    unc, conds, loops, bools = analyze.analyze_template(src)
    m,_ = analyze.build_manifest(".", "t.md","markdown",unc,conds,loops,bools,"/nonexistent")
    r = {}
    r["variables"] = [(v["name"],v["type"]) for v in m["variables"]]
    r["conditionals"] = [{kk:(vv if kk not in("if_variables","else_variables") else [x["name"] for x in vv]) for kk,vv in c.items()} for c in m["conditionals"]]
    r["loops"] = [{"collection":l["collection"],"loop_var":l["loop_var"],"vars":[x["name"] for x in l["variables"]]} for l in m["loops"]]
    r["dependencies"] = m["dependencies"]
    try:
        r["render"] = jinja2.Template(src).render(**ctx)
    except Exception as e:
        r["render"] = f"ERROR {type(e).__name__}: {e}"
    out[k]=r
print(yaml.safe_dump(out, sort_keys=False, allow_unicode=True, width=200))
