"""Round-2 probes of docxtpl 0.20.2 behaviour relevant to PRD ENG-3, ENG-15, ENG-16, AUT-5."""
import os, sys, zipfile, re, traceback
sys.path.insert(0, os.path.dirname(__file__))
from mk import build, p
import jinja2
from jinja2.sandbox import ImmutableSandboxedEnvironment
from docxtpl import DocxTemplate

OUT = os.path.join(os.path.dirname(__file__), "..", "out")
os.makedirs(OUT, exist_ok=True)
SECT = '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/></w:sectPr>'
SECT_LAND = '<w:pPr><w:sectPr><w:pgSz w:w="16838" w:h="11906" w:orient="landscape"/></w:sectPr></w:pPr>'


def strict_env(sandbox=False):
    cls = ImmutableSandboxedEnvironment if sandbox else jinja2.Environment
    return cls(undefined=jinja2.StrictUndefined, autoescape=True)


def render(src, ctx, name, env=None):
    t = DocxTemplate(src)
    out = os.path.join(OUT, name)
    try:
        t.render(ctx, env or strict_env(), autoescape=True)
        t.save(out)
        return out, None
    except Exception as e:
        return out, f"{type(e).__name__}: {str(e)[:160]}"


def part(path, name):
    with zipfile.ZipFile(path) as z:
        return z.read(name).decode("utf-8") if name in z.namelist() else None


def text(xml):
    return "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", xml or ""))


def run(label, fn):
    print(f"\n=== {label}")
    try:
        fn()
    except Exception:
        traceback.print_exc(limit=1)


# P1: footnotes rendered once per section -> a value containing Jinja is re-evaluated
def p1():
    fn = '<w:footnote w:id="1">' + p("Signed for {{ party }}") + "</w:footnote>"
    for nsect in (1, 2):
        body = p("Body {{ party }}", SECT_LAND if nsect == 2 else "") + SECT
        src = os.path.join(OUT, f"p1_src_{nsect}.docx")
        build(src, body, footnotes=fn)
        out, err = render(src, {"party": "Acme {{ 7*7 }} Ltd"}, f"p1_out_{nsect}.docx")
        print(f"sections={nsect} err={err} body={text(part(out,'word/document.xml'))!r} footnote={text(part(out,'word/footnotes.xml'))!r}")


# P2: server-side template injection from a TEMPLATE (shared pack) - default env vs sandbox
def p2():
    payload = "{{ cycler.__init__.__globals__.os.getcwd() }}"
    src = os.path.join(OUT, "p2_src.docx")
    build(src, p("Hello " + payload) + SECT)
    for sb in (False, True):
        out, err = render(src, {}, f"p2_out_{sb}.docx", strict_env(sandbox=sb))
        print(f"sandbox={sb} err={err} body={text(part(out,'word/document.xml')) if not err else ''!r}")
    # sandbox still renders a normal template with filters and loops
    src2 = os.path.join(OUT, "p2b_src.docx")
    build(src2, p("{% for x in items %}{{ x.name|upper }};{% endfor %}") + SECT)
    out, err = render(src2, {"items": [{"name": "a&b"}, {"name": "c"}]}, "p2b_out.docx", strict_env(True))
    print("sandbox normal template:", err, repr(text(part(out, "word/document.xml"))))


# P3: control characters in values (Word copy-paste carries \x0b, \x07, \x0c)
def p3():
    src = os.path.join(OUT, "p3_src.docx")
    build(src, p("Addr: {{ a }} end") + SECT, footer=p("Ref {{ a }}"))
    for v in ("Line1\x0bLine2", "Bell\x07x", "ok\tTab"):
        out, err = render(src, {"a": v}, "p3_out.docx")
        print(f"value={v!r} err={err} body={text(part(out,'word/document.xml')) if not err else ''!r}")
    src2 = os.path.join(OUT, "p3b_src.docx")
    build(src2, p("Addr: {{ a }} end") + SECT)
    out, err = render(src2, {"a": "Line1\x0bLine2"}, "p3b_out.docx")
    print(f"body-only \\x0b err={err} body={text(part(out,'word/document.xml')) if not err else ''!r}")


# P4: Word autocorrect / autoformat characters inside tags
def p4():
    cases = {
        "nbsp": "{{ x }}",
        "endash_ws": "{%– if y %}Y{% endif %}",
        "emdash": "{{ a—b }}",
        "ellipsis": "{{ x }}…",
        "fullwidth_brace": "｛｛ x ｝｝",
        "smart_in_filter": "{{ d|date(“d MMMM”) }}",
        "nbsp_in_block": "{% if y %}Y{% endif %}",
    }
    for k, tag in cases.items():
        src = os.path.join(OUT, f"p4_{k}.docx")
        build(src, p(tag) + SECT)
        t = DocxTemplate(src)
        try:
            v = t.get_undeclared_template_variables(jinja2.Environment())
        except Exception as e:
            v = f"{type(e).__name__}: {str(e)[:90]}"
        print(f"{k:16} vars={v}")


# P5: {%p if %} removing the only paragraph of a table cell; and a paragraph carrying sectPr
def p5():
    cell = '<w:tbl><w:tblGrid><w:gridCol w:w="4000"/></w:tblGrid><w:tr><w:tc>' + p("{%p if y %}") + p("Only text") + p("{%p endif %}") + "</w:tc></w:tr></w:tbl>"
    src = os.path.join(OUT, "p5a_src.docx")
    build(src, cell + p("after") + SECT)
    out, err = render(src, {"y": False}, "p5a_out.docx")
    d = part(out, "word/document.xml")
    tc = re.search(r"<w:tc>(.*?)</w:tc>", d, re.S)
    print("cell after false branch:", err, "| w:p in cell:", tc.group(1).count("<w:p") if tc else "no tc", "|", (tc.group(1)[:120] if tc else ""))
    # section break inside optional block
    body = p("{%p if y %}") + p("Schedule (landscape)", SECT_LAND) + p("{%p endif %}") + p("Portrait part") + SECT
    src = os.path.join(OUT, "p5b_src.docx")
    build(src, body)
    for y in (True, False):
        out, err = render(src, {"y": y}, f"p5b_out_{y}.docx")
        d = part(out, "word/document.xml")
        print(f"y={y} err={err} sectPr count={d.count('<w:sectPr')} landscape={'landscape' in d}")


# P6: endnotes and comments are not rendered; leftover tags
def p6():
    src = os.path.join(OUT, "p6_src.docx")
    en = '<w:endnote w:id="1">' + p("Endnote {{ party }}") + "</w:endnote>"
    cm = '<w:comment w:id="0" w:author="Jane Partner" w:initials="JP">' + p("Check {{ party }} with client Helios") + "</w:comment>"
    build(src, p("Body {{ party }}") + SECT, endnotes=en, comments=cm)
    t = DocxTemplate(src)
    print("undeclared:", t.get_undeclared_template_variables(jinja2.Environment()))
    out, err = render(src, {"party": "Acme"}, "p6_out.docx")
    print("err", err, "| endnote:", text(part(out, "word/endnotes.xml")), "| comment:", text(part(out, "word/comments.xml")))


# P7: metadata carried from template into every generated document
def p7():
    src = os.path.join(OUT, "p7_src.docx")
    settings = '<w:attachedTemplate r:id="rT"/><w:rsids><w:rsidRoot w:val="00A1B2C3"/><w:rsid w:val="00A1B2C3"/></w:rsids>'
    build(src, p("Body {{ party }}") + SECT, settings=settings, core_title="NDA - Helios Grid (signed)", app_company="Helios Grid Pte Ltd", custom={"DocID": "ACTIVE/123456.1", "ClientMatter": "HEL-0042"})
    out, err = render(src, {"party": "Acme"}, "p7_out.docx")
    print("err", err)
    for n in ("docProps/core.xml", "docProps/app.xml", "docProps/custom.xml", "word/settings.xml"):
        x = part(out, n)
        print(n, "->", re.sub(r"<\?xml[^>]*>", "", x)[:400] if x else None)


if __name__ == "__main__":
    for i, f in enumerate([p1, p2, p3, p4, p5, p6, p7], 1):
        run(f"P{i} {f.__doc__ or ''}", f)
