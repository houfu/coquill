import os,sys
sys.path.insert(0,os.path.dirname(__file__))
from mk import build,p
from probes import render,part,text,OUT,SECT,SECT_LAND,strict_env
fn='<w:footnote w:id="1">'+p("Signed for {{ party }}")+'</w:footnote>'
src=os.path.join(OUT,'p1b_src.docx'); build(src,p("Body {{ party }}",SECT_LAND)+SECT,footnotes=fn)
val="Acme {{ cycler.__init__.__globals__.os.getcwd() }} Ltd"
for sb in (False,True):
    out,err=render(src,{'party':val},f'p1b_out_{sb}.docx',strict_env(sandbox=sb))
    print(f'answer-value payload, 2 sections, sandbox={sb}: err={err} footnote={text(part(out,"word/footnotes.xml")) if not err else ""!r}')
