import os,sys,re,zipfile
sys.path.insert(0,os.path.dirname(__file__))
from mk import build,p
from probes import render,part,text,OUT
PORT='<w:pPr><w:sectPr><w:footerReference w:type="default" r:id="rFt"/><w:pgSz w:w="11906" w:h="16838"/></w:sectPr></w:pPr>'
LAND='<w:sectPr><w:pgSz w:w="16838" w:h="11906" w:orient="landscape"/></w:sectPr>'
body=p("Main agreement text (portrait, firm footer)")+p("{%p if has_schedule %}")+p("Schedule 1 (last para of portrait section)",PORT)+p("{%p endif %}")+p("Annex A: wide table (landscape)")+LAND
src=os.path.join(OUT,'p5c_src.docx'); build(src,body,footer=p("Firm footer {{ ref }}"))
for y in (True,False):
    out,err=render(src,{'has_schedule':y,'ref':'R1'},f'p5c_out_{y}.docx')
    d=part(out,'word/document.xml')
    print(f'has_schedule={y} err={err} sections={d.count("<w:sectPr")} footerRefs={d.count("footerReference")} -> main text now in a landscape-only section: {d.count("<w:sectPr")==1}')
