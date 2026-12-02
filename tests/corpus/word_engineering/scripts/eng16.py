"""ENG-16 feasibility: does docxtpl.patch_xml on RAW part text (what a stdlib zipfile reader would have)
give the same Jinja AST as on docxtpl's lxml-serialised body?"""
import sys, zipfile, re, glob
import jinja2
from jinja2 import meta
from docxtpl import DocxTemplate
env = jinja2.Environment()
def ast_sig(xml):
    t = env.parse(xml)
    nodes = [type(n).__name__ + ":" + str(getattr(n, "name", "")) for n in t.find_all((jinja2.nodes.Name, jinja2.nodes.If, jinja2.nodes.For, jinja2.nodes.Filter, jinja2.nodes.Getattr))]
    return sorted(meta.find_undeclared_variables(t)), nodes
for path in sys.argv[1:]:
    d = DocxTemplate(path); d.init_docx()
    lx = d.patch_xml(d.get_xml())
    raw = zipfile.ZipFile(path).read("word/document.xml").decode("utf-8")
    body = raw[raw.find("<w:body"):raw.rfind("</w:body>") + 9]
    rw = d.patch_xml(body)
    a, b = ast_sig(lx), ast_sig(rw)
    print(path.split("/")[-2] + "/" + path.split("/")[-1], "| vars lxml", len(a[0]), "raw", len(b[0]), "| same vars", a[0] == b[0], "| same node sequence", a[1] == b[1], "| nodes", len(a[1]))
